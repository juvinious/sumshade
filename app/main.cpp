#include <QApplication>

#include <cstdio>

#include "calculator_window.hpp"
#include "launch/single_instance.hpp"
#include "session/session.hpp"
#include "tray/tray.hpp"

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("sumshade"));
    app.setApplicationDisplayName(QStringLiteral("Sumshade"));
    app.setDesktopFileName(QStringLiteral("sumshade"));

    // Decide before touching session state or creating any window or tray icon.
    sumshade::launch::SingleInstance instance;
    switch (instance.start()) {
    case sumshade::launch::SingleInstance::Role::Activated:
        return 0;  // The running calculator was asked to show itself.
    case sumshade::launch::SingleInstance::Role::Unresponsive:
        std::fprintf(stderr, "sumshade: %s\n", qPrintable(instance.errorString()));
        return 1;
    case sumshade::launch::SingleInstance::Role::Standalone:
        std::fprintf(stderr, "sumshade: starting without single-instance launch: %s\n",
                     qPrintable(instance.errorString()));
        break;
    case sumshade::launch::SingleInstance::Role::Primary:
        break;
    }

    sumshade::Session session;
    (void)session.load(); // Missing or invalid state leaves the calculator at its default.

    sumshade::Tray* activeTray = nullptr;
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        (void)session.afterKey(key); // A failed write does not undo the key press.
        if (activeTray && key == calc::Key::Clear && session.clearSavedHistoryOnReset()) {
            activeTray->refreshVisibleHistory();
        }
    });
    window.showAtStartup();
    sumshade::Tray tray(window, QSystemTrayIcon::isSystemTrayAvailable,
                        [&session] { return session.recentHistory(); },
                        session.clearSavedHistoryOnReset(), [&session](bool enabled) {
                            (void)session.setClearSavedHistoryOnReset(enabled);
                        });
    activeTray = &tray;
    instance.setActivationHandler([&window] { window.showOrRaise(); });
    return app.exec();
}
