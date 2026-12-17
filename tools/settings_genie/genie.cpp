#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dwmapi.h>
#include <DispatcherQueue.h>
#include <windows.ui.composition.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.System.h>
#include <winrt/Windows.UI.Composition.h>
#include <winrt/Windows.UI.Composition.Core.h>
#include <winrt/Windows.UI.Composition.Desktop.h>
#include <memory>
#include <vector>

namespace comp = winrt::Windows::UI::Composition;
namespace abi = ABI::Windows::UI::Composition;
namespace dx = winrt::Windows::Graphics::DirectX;
using winrt::Windows::System::DispatcherQueue;
using winrt::Windows::System::DispatcherQueueController;
using winrt::check_hresult;
#define API extern "C" __declspec(dllexport)

struct Strip {
    int32_t left, top, right, bottom, source_left, source_right;
};

// All calls on the settings worker's Qt GUI thread. Only shutdown at GUI exit:
// closing a DispatcherQueue can terminate the calling thread's message loop.
struct Runtime {
    DispatcherQueueController owned{nullptr};
    comp::Core::CompositorController controller{nullptr};
    comp::CompositionGraphicsDevice graphics{nullptr};
    winrt::com_ptr<ID3D11Device> gpu;
    winrt::com_ptr<ID3D11DeviceContext> context;

    void init() {
        if (graphics) {
            check_hresult(gpu->GetDeviceRemovedReason());
            return;
        }
        if (!owned && !DispatcherQueue::GetForCurrentThread()) {
            DispatcherQueueOptions options{sizeof(options), DQTYPE_THREAD_CURRENT, DQTAT_COM_NONE};
            check_hresult(CreateDispatcherQueueController(options,
                reinterpret_cast<PDISPATCHERQUEUECONTROLLER*>(winrt::put_abi(owned))));
        }
        if (!controller) controller = comp::Core::CompositorController{};
        if (!gpu) check_hresult(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
            gpu.put(), nullptr, context.put()));
        auto interop = controller.Compositor().as<abi::ICompositorInterop>();
        check_hresult(interop->CreateGraphicsDevice(gpu.as<IDXGIDevice>().get(),
            reinterpret_cast<abi::ICompositionGraphicsDevice**>(winrt::put_abi(graphics))));
    }

    comp::CompositionDrawingSurface upload(const void* pixels, UINT w, UINT h, UINT pitch) {
        auto surface = graphics.CreateDrawingSurface({float(w), float(h)},
            dx::DirectXPixelFormat::B8G8R8A8UIntNormalized, dx::DirectXAlphaMode::Premultiplied);
        auto drawing = surface.as<abi::ICompositionDrawingSurfaceInterop>();
        winrt::com_ptr<IDXGISurface> dest;
        POINT offset{};
        check_hresult(drawing->BeginDraw(nullptr, IID_PPV_ARGS(dest.put()), &offset));
        // The texture can be an atlas, with a nonzero origin for our surface.
        auto texture = dest.try_as<ID3D11Texture2D>();
        if (texture) {
            UINT x = UINT(offset.x), y = UINT(offset.y);
            D3D11_BOX box{x, y, 0, x + w, y + h, 1};
            context->UpdateSubresource(texture.get(), 0, &box, pixels, pitch, 0);
        }
        check_hresult(drawing->EndDraw());
        if (!texture) throw winrt::hresult_no_interface();
        return surface;
    }
};

// No WinRT objects in static destructors under the DLL loader lock.
static Runtime* runtime = nullptr;

struct Column {
    comp::SpriteVisual glass, content;
    comp::CompositionSurfaceBrush brush;
};

struct Genie {
    comp::Compositor compositor{runtime->controller.Compositor()};
    comp::Desktop::DesktopWindowTarget target{nullptr};
    comp::ContainerVisual root{compositor.CreateContainerVisual()};
    comp::CompositionBackdropBrush backdrop{compositor.CreateHostBackdropBrush()};
    comp::CompositionDrawingSurface image;
    float image_height;
    std::vector<Column> columns;

    Genie(HWND hwnd, const void* pixels, UINT w, UINT h, UINT pitch)
        : image(runtime->upload(pixels, w, h, pitch)), image_height(float(h)) {
        auto desktop = compositor.as<abi::Desktop::ICompositorDesktopInterop>();
        check_hresult(desktop->CreateDesktopWindowTarget(hwnd, FALSE,
            reinterpret_cast<abi::Desktop::IDesktopWindowTarget**>(winrt::put_abi(target))));
        target.Root(root);
        columns.reserve(128);
    }

    void draw(const Strip* strips, unsigned count, float opacity) {
        while (columns.size() < count) {
            Column c{compositor.CreateSpriteVisual(), compositor.CreateSpriteVisual(),
                     compositor.CreateSurfaceBrush(image)};
            c.brush.Stretch(comp::CompositionStretch::None);
            c.brush.HorizontalAlignmentRatio(0);
            c.brush.VerticalAlignmentRatio(0);
            c.glass.Brush(backdrop);
            c.content.Brush(c.brush);
            c.glass.Children().InsertAtTop(c.content);
            root.Children().InsertAtTop(c.glass);
            columns.push_back(std::move(c));
        }
        for (unsigned i = 0; i < columns.size(); ++i) {
            auto& c = columns[i];
            if (i >= count || strips[i].right <= strips[i].left || strips[i].bottom <= strips[i].top
                    || strips[i].source_right <= strips[i].source_left) {
                c.glass.IsVisible(false);
                continue;
            }
            const Strip& r = strips[i];
            float w = float(r.right - r.left), h = float(r.bottom - r.top);
            float sx = w / (r.source_right - r.source_left);
            c.glass.IsVisible(true);
            c.glass.Offset({float(r.left), float(r.top), 0});
            c.glass.Size({w, h});
            c.content.Size({w, h});
            c.brush.Scale({sx, h / image_height});
            c.brush.Offset({-r.source_left * sx, 0});
        }
        root.Opacity(opacity);
        runtime->controller.Commit();
    }
};

API HRESULT WINAPI warm_genie() try {
    if (!runtime) runtime = new Runtime;
    runtime->init();
    return S_OK;
} catch (...) { return winrt::to_hresult(); }

API HRESULT WINAPI create_genie(HWND hwnd, const void* pixels, unsigned width, unsigned height,
                                 unsigned pitch, void** out) try {
    if (!out) return E_POINTER;
    *out = nullptr;
    if (!pixels || !width || !height || pitch / 4 < width) return E_INVALIDARG;
    BOOL enabled = TRUE;
    check_hresult(DwmSetWindowAttribute(hwnd, DWMWA_USE_HOSTBACKDROPBRUSH, &enabled, sizeof(enabled)));
    check_hresult(warm_genie());
    *out = new Genie(hwnd, pixels, width, height, pitch);
    return S_OK;
} catch (...) { return winrt::to_hresult(); }

API HRESULT WINAPI draw_genie(void* handle, const Strip* strips, unsigned count, float opacity) try {
    if (!handle || (!strips && count)) return E_INVALIDARG;
    static_cast<Genie*>(handle)->draw(strips, count, opacity);
    return S_OK;
} catch (...) { return winrt::to_hresult(); }

API void WINAPI close_genie(void* handle) {
    if (!handle) return;
    std::unique_ptr<Genie> genie(static_cast<Genie*>(handle));
    try {
        genie->target.Root(nullptr);
        if (runtime) runtime->controller.Commit();
    } catch (...) {}
    try { genie->target.Close(); } catch (...) {}
}

// Call once after closing all animation windows, before GUI thread teardown.
API void WINAPI close_runtime() {
    if (!runtime) return;
    std::unique_ptr<Runtime> end(runtime);
    runtime = nullptr;
    end->graphics = nullptr;
    if (end->controller) {
        try { end->controller.Close(); } catch (...) {}
        end->controller = nullptr;
    }
    if (end->owned) {
        try { end->owned.ShutdownQueueAsync(); } catch (...) {}
    }
}
