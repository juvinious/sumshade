#pragma once

#include <functional>

#include <QDialog>
#include <QList>
#include <QMenu>
#include <QStringList>
#include <QSystemTrayIcon>

#include "app/history_entry.hpp"

class CalculatorWindow;
class QLabel;

namespace sumshade {

class Tray final : public QObject {
public:
    using RecentHistoryProvider = std::function<QList<HistoryEntry>()>;

    // The window must outlive the tray. The availability probe can be replaced
    // to exercise the lifecycle without a desktop tray host. When History
    // opens, the provider supplies the current entries in oldest-first order.
    // Supply the loaded preference and a handler for user changes.
    explicit Tray(CalculatorWindow& window,
                  std::function<bool()> isAvailable = QSystemTrayIcon::isSystemTrayAvailable,
                  RecentHistoryProvider recentHistory = {},
                  bool clearSavedHistoryOnReset = false,
                  std::function<void(bool)> setClearSavedHistoryOnReset = {});

    // Adapter for result-only callers, pending application/session wiring.
    using RecentResultsProvider = std::function<QStringList()>;
    Tray(CalculatorWindow& window, std::function<bool()> isAvailable,
         RecentResultsProvider recentResults);
    ~Tray() override;

    // The next opening always reads fresh data; update an already-open menu too.
    void refreshVisibleHistory();

private:
    class HistoryMenu;
    void showAbout();

    CalculatorWindow& window_;
    QDialog information_;
    QLabel* informationText_;
    QMenu menu_;
    HistoryMenu* history_;
    QSystemTrayIcon icon_;
};

}  // namespace sumshade
