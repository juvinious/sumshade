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

    CalculatorWindow window(&session.calculator(), [&session](calc::Key key) {
        (void)session.afterKey(key); // A failed write does not undo the key press.
    });
    window.showAtStartup();
    sumshade::Tray tray(window, QSystemTrayIcon::isSystemTrayAvailable,
                        sumshade::Tray::RecentHistoryProvider{[&session] {
                            return session.recentHistory();
                        }});
    return app.exec();
}
