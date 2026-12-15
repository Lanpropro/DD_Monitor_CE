// Isolated Windows benchmark. All exports run on the creating GUI thread.
#include <windows.h>
#include <d3d11.h>
#include <dcomp.h>
#include <wrl/client.h>
#include <memory>
#include <vector>

using Microsoft::WRL::ComPtr;

struct Canvas {
    ComPtr<IDCompositionTarget> target;
    ComPtr<IDCompositionVisual> root;
};

struct Wall {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<IDCompositionDevice> compositor;
    std::vector<Canvas> tiles;
};

#define API extern "C" __declspec(dllexport)
#define CHECK(call) do { HRESULT result = (call); if (FAILED(result)) return result; } while (false)

API HRESULT create_wall(HWND* videos, unsigned count, Wall** output) {
    auto wall = std::make_unique<Wall>();
    CHECK(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
          D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
          &wall->device, nullptr, &wall->context));
    ComPtr<IDXGIDevice> dxgi;
    CHECK(wall->device.As(&dxgi));
    CHECK(DCompositionCreateDevice(dxgi.Get(), IID_PPV_ARGS(&wall->compositor)));
    wall->tiles.resize(count);
    for (unsigned i = 0; i < count; ++i) {
        auto& tile = wall->tiles[i];
        CHECK(wall->compositor->CreateTargetForHwnd(videos[i], TRUE, &tile.target));
        CHECK(wall->compositor->CreateVisual(&tile.root));
        CHECK(tile.target->SetRoot(tile.root.Get()));
    }
    *output = wall.release();
    return S_OK;
}

API HRESULT clear_tile(Wall* wall, unsigned index) {
    if (index >= wall->tiles.size()) return E_INVALIDARG;
    return wall->tiles[index].root->RemoveAllVisuals();
}

// Upload a premultiplied Qt bitmap once. DWM advances X between commits.
API HRESULT add_text(Wall* wall, unsigned index, const void* bgra, UINT width, UINT height,
                     UINT pitch, float scale, float x, float y, float speed) {
    if (index >= wall->tiles.size()) return E_INVALIDARG;
    auto& tile = wall->tiles[index];
    auto& dc = wall->compositor;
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
        wall->context->UpdateSubresource(texture.Get(), 0, &box, bgra, pitch, 0);
    }
    CHECK(surface->EndDraw());
    CHECK(query);
    ComPtr<IDCompositionVisual> visual;
    CHECK(dc->CreateVisual(&visual));
    CHECK(visual->SetContent(surface.Get()));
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
    return tile.root->AddVisual(visual.Get(), TRUE, nullptr);
}

API HRESULT commit_wall(Wall* wall) {
    return wall->compositor->Commit();
}

API void close_wall(Wall* wall) {
    delete wall;
}
