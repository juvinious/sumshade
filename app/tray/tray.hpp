#pragma once

#include <functional>

#include <QDialog>
#include <QMenu>
#include <QStringList>
#include <QSystemTrayIcon>

class CalculatorWindow;
class QLabel;

namespace sumshade {

class Tray final : public QObject {
public:
    using RecentResultsProvider = std::function<QStringList()>;

    // The window must outlive the tray. The availability probe can be replaced
    // to exercise the lifecycle without a desktop tray host. When History
    // opens, the provider supplies the stored result texts in oldest-first order.
    explicit Tray(CalculatorWindow& window,
                  std::function<bool()> isAvailable = QSystemTrayIcon::isSystemTrayAvailable,
                  RecentResultsProvider recentResults = {});
    ~Tray() override;

private:
    void showInformation(const QString& title, const QString& text, bool showRepositoryLink);

    CalculatorWindow& window_;
    QDialog information_;
    QLabel* informationText_;
    QLabel* repositoryLink_;
    QMenu menu_;
    QSystemTrayIcon icon_;
};

}  // namespace sumshade
