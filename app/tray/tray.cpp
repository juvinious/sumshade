#include "tray.hpp"
#include "app/calculator_window.hpp"

#include <QClipboard>
#include <QCoreApplication>
#include <QDialogButtonBox>
#include <QGuiApplication>
#include <QLabel>
#include <QPainter>
#include <QVBoxLayout>

#include <algorithm>
#include <utility>

namespace {

// The project's main branch tracks upstream/main; remote.upstream.url is
// git@github.com:juvinious/sumshade.git. Keep the canonical HTTPS link in the
// binary so About also works in source archives and downstream checkouts.
constexpr auto repositoryUrl = "https://github.com/juvinious/sumshade";
constexpr qsizetype historyMenuLimit = 5;

QIcon calculatorIcon()
{
    QPixmap pixmap(64, 64);
    pixmap.fill(Qt::transparent);
    QPainter painter(&pixmap);
    painter.setRenderHint(QPainter::Antialiasing);
    painter.setPen(Qt::NoPen);
    painter.setBrush(QColor(64, 54, 91));
    painter.drawRoundedRect(QRect(4, 2, 56, 60), 10, 10);
    painter.setBrush(QColor(233, 220, 255));
    painter.drawRoundedRect(QRect(12, 10, 40, 13), 3, 3);
    painter.drawRoundedRect(QRect(12, 30, 17, 9), 2, 2);
    painter.drawRoundedRect(QRect(12, 45, 17, 9), 2, 2);
    painter.drawRoundedRect(QRect(35, 30, 17, 9), 2, 2);
    painter.setBrush(QColor(247, 174, 101));
    painter.drawRoundedRect(QRect(35, 45, 17, 9), 2, 2);
    painter.end();
    return QIcon(pixmap);
}

}  // namespace

namespace sumshade {

Tray::Tray(CalculatorWindow& window, std::function<bool()> isAvailable,
           RecentResultsProvider recentResults)
    : window_(window),
      informationText_(new QLabel(&information_)),
      repositoryLink_(new QLabel(&information_)),
      icon_(calculatorIcon(), this)
{
    // This dialog is independent of the calculator, which can be hidden.
    // In particular, closing it must not quit a tray-resident instance.
    information_.setAttribute(Qt::WA_QuitOnClose, false);
    informationText_->setObjectName(QStringLiteral("trayInformationText"));
    informationText_->setTextFormat(Qt::PlainText);

    repositoryLink_->setObjectName(QStringLiteral("repositoryLink"));
    repositoryLink_->setTextFormat(Qt::RichText);
    repositoryLink_->setText(
        QStringLiteral("<a href=\"%1\">%1</a>").arg(QString::fromLatin1(repositoryUrl)));
    repositoryLink_->setTextInteractionFlags(Qt::TextBrowserInteraction);
    repositoryLink_->setOpenExternalLinks(true);

    auto* layout = new QVBoxLayout(&information_);
    layout->addWidget(informationText_);
    layout->addWidget(repositoryLink_, 0, Qt::AlignLeft);
    auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok, &information_);
    layout->addWidget(buttons);
    connect(buttons, &QDialogButtonBox::accepted, &information_, &QDialog::accept);

    menu_.addAction(tr("About"), this, [this] {
        const auto version = QStringLiteral(SUMSHADE_BUILD_VERSION);
        const auto build = version.isEmpty() ? tr("Development build") : tr("Version %1").arg(version);
        showInformation(tr("About Sumshade"), QStringLiteral("Sumshade\n%1").arg(build), true);
    });
    menu_.addAction(tr("Configuration"), this, [this] {
        showInformation(tr("Configuration"), tr("Sumshade does not have configurable settings yet."),
                        false);
    });
    auto* history = menu_.addMenu(tr("History"));
    const auto emptyText = tr("No recent results");
    // Keep the submenu navigable before its first aboutToShow signal.
    history->addAction(emptyText)->setEnabled(false);
    connect(history, &QMenu::aboutToShow, history,
            [history, emptyText, recentResults = std::move(recentResults)] {
                const auto results = recentResults ? recentResults() : QStringList{};
                history->clear();
                if (results.isEmpty()) {
                    history->addAction(emptyText)->setEnabled(false);
                    return;
                }

                const auto count = std::min(results.size(), historyMenuLimit);
                for (qsizetype i = 0; i < count; ++i) {
                    const auto text = results.at(results.size() - 1 - i);
                    history->addAction(text, history, [text] {
                        QGuiApplication::clipboard()->setText(text, QClipboard::Clipboard);
                    });
                }
            });
    menu_.addSeparator();
    menu_.addAction(tr("Quit"), this, &QCoreApplication::quit);

    icon_.setToolTip(QStringLiteral("Sumshade"));
    icon_.setContextMenu(&menu_);
    connect(&icon_, &QSystemTrayIcon::activated, this, [this](QSystemTrayIcon::ActivationReason reason) {
        if (reason == QSystemTrayIcon::Trigger) {
            window_.showOrRaise();
        }
    });
    // Request registration even if the host is absent at launch. On supported
    // desktops Qt can then add the icon when a host becomes available.
    icon_.show();
    window_.setHideOnDismiss([this, isAvailable = std::move(isAvailable)] {
        return icon_.isVisible() && isAvailable();
    });
}

Tray::~Tray()
{
    window_.setHideOnDismiss({});
}

void Tray::showInformation(const QString& title, const QString& text, bool showRepositoryLink)
{
    const bool overOverlay = window_.isVisible() &&
                             window_.windowFlags().testFlag(Qt::WindowStaysOnTopHint);
    information_.setWindowFlag(Qt::WindowStaysOnTopHint, overOverlay);
    information_.setWindowTitle(title);
    informationText_->setText(text);
    repositoryLink_->setVisible(showRepositoryLink);
    information_.adjustSize();
    information_.show();
    information_.raise();
    information_.activateWindow();
}

}  // namespace sumshade
