#include <QApplication>

#include "calculator_window.hpp"
#include "session/session.hpp"
#include "tray/tray.hpp"

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("sumshade"));
    app.setApplicationDisplayName(QStringLiteral("Sumshade"));
    app.setDesktopFileName(QStringLiteral("sumshade"));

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
    return app.exec();
}
