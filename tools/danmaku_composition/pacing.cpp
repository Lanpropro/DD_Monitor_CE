// Quick can synchronously wait for the render thread while the GUI owns the GIL.
// Keep the entire direct slot (including its lifetime management) in C++.
#include <QtCore/QMetaMethod>
#include <QtCore/QObject>
#include <windows.h>
#include <atomic>
#include <chrono>
#include <memory>
#include <thread>

static_assert(QT_VERSION == QT_VERSION_CHECK(6, 11, 2), "Match the PySide6 runtime SDK");

struct Pacer {
    using Clock = std::chrono::steady_clock;
    const DWORD gui = GetCurrentThreadId();
    std::atomic<long long> periodNs{16666667};
    Clock::time_point last{};
    HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                          TIMER_MODIFY_STATE | SYNCHRONIZE);

    ~Pacer() { if (timer) CloseHandle(timer); }

    void pace() {
        if (GetCurrentThreadId() == gui) return;
        const auto period = std::chrono::nanoseconds(periodNs.load());
        const auto remaining = last + period - Clock::now();
        // Allow jitter when the driver already throttles swaps.
        if (remaining > period / 20) {
            LARGE_INTEGER due;
            due.QuadPart = -std::chrono::duration_cast<std::chrono::nanoseconds>(remaining).count() / 100;
            if (timer && SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE))
                WaitForSingleObject(timer, DWORD(period.count() / 1000000 + 5));
            else
                std::this_thread::sleep_for(remaining);
        }
        last = Clock::now();
    }
};

extern "C" __declspec(dllexport) Pacer *install_pacer(QObject *window) {
    const auto *meta = window->metaObject();
    const auto signal = meta->method(meta->indexOfSignal("frameSwapped()"));
    auto state = std::make_shared<Pacer>();
    if (!QMetaObject::connect(window, signal, window, [state] { state->pace(); }, Qt::DirectConnection))
        return nullptr;
    return state.get();
}

extern "C" __declspec(dllexport) void set_period(Pacer *state, long long ns) {
    state->periodNs.store(ns);
}
