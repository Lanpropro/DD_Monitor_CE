// Called on the Qt GUI thread. Each video HWND has a target, all share one device.
#include <windows.h>
#include <d3d11.h>
#include <dcomp.h>
#include <wrl/client.h>
#include <map>
#include <memory>

using Microsoft::WRL::ComPtr;
#define API extern "C" __declspec(dllexport)
#define CHECK(call) do { HRESULT result = (call); if (FAILED(result)) return result; } while (false)

struct Device {
    ComPtr<ID3D11Device> gpu;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<IDCompositionDevice> dc;

    HRESULT init() {
        CHECK(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
              D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
              &gpu, nullptr, &context));
        ComPtr<IDXGIDevice> dxgi;
        CHECK(gpu.As(&dxgi));
        return DCompositionCreateDevice(dxgi.Get(), IID_PPV_ARGS(&dc));
    }
};

struct Canvas {
    std::shared_ptr<Device> device;
    ComPtr<IDCompositionTarget> target;
    ComPtr<IDCompositionVisual> root;
    ComPtr<IDCompositionEffectGroup> effect;
    ComPtr<IDCompositionVisual> wallpaper;
    std::map<UINT64, ComPtr<IDCompositionVisual>> text;
};

API HRESULT create_canvas(HWND video, Canvas** output) try {
    static std::weak_ptr<Device> shared;
    auto tile = std::make_unique<Canvas>();
    tile->device = shared.lock();
    if (!tile->device) {
        tile->device = std::make_shared<Device>();
        CHECK(tile->device->init());
        shared = tile->device;
    }
    auto& dc = tile->device->dc;
    CHECK(dc->CreateTargetForHwnd(video, TRUE, &tile->target));
    CHECK(dc->CreateVisual(&tile->root));
    CHECK(dc->CreateEffectGroup(&tile->effect));
    CHECK(tile->root->SetEffect(tile->effect.Get()));
    CHECK(tile->target->SetRoot(tile->root.Get()));
    *output = tile.release();
    return S_OK;
} catch (const std::bad_alloc&) {
    return E_OUTOFMEMORY;
}

// mpv owns the swap chain and resizes its buffers in place. Only the video
// visual is stretched; the Qt chrome above it stays at native resolution.
API HRESULT set_wallpaper(Canvas* tile, IUnknown* chain, float scaleX, float scaleY) {
    if (!chain || scaleX <= 0 || scaleY <= 0) return E_INVALIDARG;
    if (!tile->wallpaper) {
        CHECK(tile->device->dc->CreateVisual(&tile->wallpaper));
        CHECK(tile->root->AddVisual(tile->wallpaper.Get(), TRUE, nullptr));
    }
    CHECK(tile->wallpaper->SetContent(chain));
    D2D_MATRIX_3X2_F matrix{scaleX, 0, 0, scaleY, 0, 0};
    return tile->wallpaper->SetTransform(matrix);
}

// Only count a single ordinary foreground window whose client area covers
// the entire wallpaper. Ignore popups, shaped and translucent windows.
API BOOL wallpaper_covered(HWND wallpaper) {
    HWND front = GetForegroundWindow();
    HWND host = GetAncestor(wallpaper, GA_ROOT);
    if (!front || !host || front == host || IsIconic(front) || !IsWindowVisible(front))
        return FALSE;
    DWORD process = 0;
    GetWindowThreadProcessId(front, &process);
    if (process == GetCurrentProcessId() || (GetWindowLongW(host, GWL_EXSTYLE) & WS_EX_TOPMOST))
        return FALSE;
    if (GetWindowLongW(front, GWL_EXSTYLE) & (WS_EX_LAYERED | WS_EX_TRANSPARENT |
            WS_EX_TOOLWINDOW | WS_EX_NOREDIRECTIONBITMAP))
        return FALSE;
    RECT cover{}, area{}, shape{};
    if (!GetClientRect(front, &cover) || !GetWindowRect(wallpaper, &area) || IsRectEmpty(&area))
        return FALSE;
    if (GetWindowRgnBox(front, &shape) != ERROR) return FALSE;
    POINT origin{};
    if (!ClientToScreen(front, &origin)) return FALSE;
    OffsetRect(&cover, origin.x, origin.y);
    return cover.left <= area.left && cover.top <= area.top &&
           cover.right >= area.right && cover.bottom >= area.bottom;
}

API HRESULT remove_text(Canvas* tile, UINT64 id) {
    auto it = tile->text.find(id);
    if (it == tile->text.end()) return E_INVALIDARG;
    CHECK(tile->root->RemoveVisual(it->second.Get()));
    tile->text.erase(it);
    return S_OK;
}

// Only new or re-rasterized comments supply pixels. DWM advances X between commits.
API HRESULT set_text(Canvas* tile, UINT64 id, const void* bgra, UINT width, UINT height,
                     UINT pitch, float scale, float x, float y, float speed) try {
    auto& dc = tile->device->dc;
    auto& visual = tile->text[id];
    if (!visual) {
        if (!bgra) return E_INVALIDARG;
        CHECK(dc->CreateVisual(&visual));
    } else {
        CHECK(tile->root->RemoveVisual(visual.Get()));
    }
    if (bgra) {
        ComPtr<IDCompositionSurface> surface;
        CHECK(dc->CreateSurface(width, height, DXGI_FORMAT_B8G8R8A8_UNORM,
                                DXGI_ALPHA_MODE_PREMULTIPLIED, &surface));
        ComPtr<IDXGISurface> dest;
        POINT offset;
        CHECK(surface->BeginDraw(nullptr, IID_PPV_ARGS(&dest), &offset));
        ComPtr<ID3D11Texture2D> texture;
        HRESULT query = dest.As(&texture);
        if (SUCCEEDED(query)) {
            UINT left = offset.x, top = offset.y;
            D3D11_BOX box{left, top, 0, left + width, top + height, 1};
            tile->device->context->UpdateSubresource(texture.Get(), 0, &box, bgra, pitch, 0);
        }
        CHECK(surface->EndDraw());
        CHECK(query);
        CHECK(visual->SetContent(surface.Get()));
    }
    D2D_MATRIX_3X2_F matrix{scale, 0, 0, scale, 0, 0};
    CHECK(visual->SetTransform(matrix));
    CHECK(visual->SetOffsetY(y));
    if (speed > 0 && x > -(width * scale)) {
        ComPtr<IDCompositionAnimation> motion;
        CHECK(dc->CreateAnimation(&motion));
        CHECK(motion->AddCubic(0, x, -speed, 0, 0));
        CHECK(motion->End((x + width * scale) / speed, -(width * scale)));
        CHECK(visual->SetOffsetX(motion.Get()));
    } else {
        CHECK(visual->SetOffsetX(x));
    }
    // With a null reference TRUE inserts at the bottom. On wallpaper canvases
    // anchor every refreshed chrome texture explicitly above the video.
    return tile->root->AddVisual(visual.Get(), TRUE, tile->wallpaper.Get());
} catch (const std::bad_alloc&) {
    return E_OUTOFMEMORY;
}

API HRESULT check_canvas(Canvas* tile) {
    CHECK(tile->device->gpu->GetDeviceRemovedReason());
    BOOL valid = FALSE;
    CHECK(tile->device->dc->CheckDeviceState(&valid));
    return valid ? S_OK : DXGI_ERROR_DEVICE_REMOVED;
}

API HRESULT commit_canvas(Canvas* tile, float opacity) {
    CHECK(tile->effect->SetOpacity(opacity));
    return tile->device->dc->Commit();
}

API void close_canvas(Canvas* tile) {
    tile->target->SetRoot(nullptr);
    tile->device->dc->Commit();
    delete tile;
}
