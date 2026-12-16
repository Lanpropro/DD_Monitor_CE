// Read two frames from the test process's window only. Return per-video counts, no screenshots.
#include <d3d11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <chrono>
#include <iostream>
#include <thread>
#include <vector>

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using namespace std::chrono_literals;

int main(int argc, char** argv) try {
    if (argc < 4) return 1;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    init_apartment(apartment_type::multi_threaded);
    auto hwnd = reinterpret_cast<HWND>(std::stoull(argv[2]));
    DWORD pid;
    RECT bounds;
    if (!GetWindowThreadProcessId(hwnd, &pid) || pid != std::stoul(argv[1])
            || !GetWindowRect(hwnd, &bounds)) return 1;
    std::vector<RECT> areas;
    for (int i = 3; i < argc; ++i) {
        auto video = reinterpret_cast<HWND>(std::stoull(argv[i]));
        RECT area;
        if (!IsChild(hwnd, video) || !GetWindowRect(video, &area)) return 1;
        OffsetRect(&area, -bounds.left, -bounds.top);
        areas.push_back(area);
    }
    auto interop = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
    GraphicsCaptureItem item{nullptr};
    check_hresult(interop->CreateForWindow(hwnd, guid_of<GraphicsCaptureItem>(), put_abi(item)));
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    check_hresult(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
        D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
        device.put(), nullptr, context.put()));
    com_ptr<IInspectable> inspectable;
    check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(), inspectable.put()));
    const auto size = item.Size();
    auto pool = Direct3D11CaptureFramePool::CreateFreeThreaded(inspectable.as<IDirect3DDevice>(),
        DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size);
    auto session = pool.CreateCaptureSession(item);
    session.IsCursorCaptureEnabled(false);
    session.StartCapture();
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = size.Width;
    desc.Height = size.Height;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.Usage = D3D11_USAGE_STAGING;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    com_ptr<ID3D11Texture2D> sample;
    check_hresult(device->CreateTexture2D(&desc, nullptr, sample.put()));
    auto next = std::chrono::steady_clock::now() + 100ms;
    const auto deadline = next + 6s;
    int samples = 0;
    while (std::chrono::steady_clock::now() < deadline) {
        std::this_thread::sleep_for(10ms);
        auto frame = pool.TryGetNextFrame();
        if (!frame || std::chrono::steady_clock::now() < next) continue;
        if (frame.ContentSize().Width != size.Width || frame.ContentSize().Height != size.Height) return 2;
        auto access = frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        com_ptr<ID3D11Texture2D> texture;
        check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D), texture.put_void()));
        context->CopyResource(sample.get(), texture.get());
        D3D11_MAPPED_SUBRESOURCE data;
        check_hresult(context->Map(sample.get(), 0, D3D11_MAP_READ, 0, &data));
        RECT frameRect{0, 0, size.Width, size.Height};
        for (const auto& area : areas) {
            RECT r;
            if (!IntersectRect(&r, &area, &frameRect)) return 2;
            int green = 0, pink = 0;
            long long sum = 0;
            for (int y = r.top; y < r.bottom; ++y) {
                auto row = static_cast<const BYTE*>(data.pData) + data.RowPitch * y;
                for (int x = r.left; x < r.right; ++x) {
                    auto p = row + 4 * x;
                    if (p[0] < 40 && p[1] > 100 && p[2] < 40) ++green;
                    if (p[0] > 155 && p[2] > 155 && p[1] < 95) {
                        ++pink;
                        sum += x - r.left;
                    }
                }
            }
            std::cout << green << ' ' << pink << ' ' << (pink ? sum / pink : 0) << '\n';
        }
        context->Unmap(sample.get(), 0);
        if (++samples == 2) return 0;
        next = std::chrono::steady_clock::now() + 380ms;
    }
    return 3;
} catch (hresult_error const& error) {
    std::cerr << to_string(error.message()) << " HRESULT=" << std::hex << error.code().value << '\n';
    return 4;
}
