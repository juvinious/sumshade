#include "tray.hpp"
#include "app/calculator_window.hpp"

#include <QClipboard>
#include <QCoreApplication>
#include <QDialogButtonBox>
#include <QGuiApplication>
#include <QLabel>
#include <QMouseEvent>
#include <QPainter>
#include <QPointer>
#include <QTextBoundaryFinder>
#include <QVBoxLayout>

#include <algorithm>
#include <utility>

namespace {

// The project's main branch tracks upstream/main; remote.upstream.url is
// git@github.com:juvinious/sumshade.git. Keep the canonical HTTPS link in the
// binary so About also works in source archives and downstream checkouts.
constexpr auto repositoryUrl = "https://github.com/juvinious/sumshade";
constexpr qsizetype historyMenuLimit = 5;
constexpr qsizetype expressionPreviewLimit = 10;

QString expressionPreview(const QString& expression)
{
    if (expression.size() <= expressionPreviewLimit) {
        return expression;
    }
    // Count displayed characters, not UTF-16 code units.
    QTextBoundaryFinder finder(QTextBoundaryFinder::Grapheme, expression);
    for (qsizetype i = 0; i < expressionPreviewLimit; ++i) {
        if (finder.toNextBoundary() == -1) {
            return expression;
        }
    }
    const auto end = finder.position();
    return end == expression.size() ? expression : expression.left(end) + QChar(u'…');
}

void copyToClipboard(const QString& text)
{
    QGuiApplication::clipboard()->setText(text, QClipboard::Clipboard);
}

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

class Tray::HistoryMenu final : public QMenu {
public:
    HistoryMenu(const QString& title, const QString& emptyText, QMenu& parent,
                RecentHistoryProvider recentHistory)
        : QMenu(title, &parent), emptyText_(emptyText), recentHistory_(std::move(recentHistory))
    {
        // Keep the submenu navigable before its first aboutToShow signal.
        addAction(emptyText_)->setEnabled(false);
        connect(this, &QMenu::aboutToShow, this, &HistoryMenu::refresh);
    }

    void refresh()
    {
        const auto entries = recentHistory_ ? recentHistory_() : QList<HistoryEntry>{};
        clear();
        if (entries.isEmpty()) {
            addAction(emptyText_)->setEnabled(false);
            return;
        }
        const auto count = std::min(entries.size(), historyMenuLimit);
        for (qsizetype i = 0; i < count; ++i) {
            addEntry(entries.at(entries.size() - 1 - i));
        }
    }

private:
    void addEntry(const HistoryEntry& entry)
    {
        const auto equation = QStringLiteral("%1 = %2");
        const auto label = entry.expression
                               ? equation.arg(expressionPreview(*entry.expression), entry.result)
                               : entry.result;
        auto* action = addAction(label, this, [result = entry.result] { copyToClipboard(result); });
        action->setData(entry.expression ? equation.arg(*entry.expression, entry.result)
                                         : entry.result);
    }

protected:
    void hideEvent(QHideEvent* event) override
    {
        rightPressed_.clear();
        QMenu::hideEvent(event);
    }

    void mousePressEvent(QMouseEvent* event) override
    {
        if (event->button() != Qt::RightButton || !rect().contains(event->position().toPoint())) {
            QMenu::mousePressEvent(event);
            return;
        }
        auto* action = actionAt(event->position().toPoint());
        rightPressed_ = action && action->isEnabled() ? action : nullptr;
        if (rightPressed_) {
            setActiveAction(rightPressed_);
        }
        event->accept();
    }

    void mouseReleaseEvent(QMouseEvent* event) override
    {
        if (event->button() != Qt::RightButton) {
            QMenu::mouseReleaseEvent(event);
            return;
        }
        // Do not let a context-menu right release trigger the normal (result-only)
        // QAction. Require a press and release on the same enabled history row.
        event->accept();
        auto* action = actionAt(event->position().toPoint());
        const bool copy = rightPressed_ && rightPressed_ == action && action->isEnabled();
        rightPressed_.clear();
        if (copy) {
            const auto text = action->data().toString();
            hide();
            parentWidget()->hide();
            copyToClipboard(text);
        }
    }

private:
    QString emptyText_;
    RecentHistoryProvider recentHistory_;
    QPointer<QAction> rightPressed_;
};

Tray::Tray(CalculatorWindow& window, std::function<bool()> isAvailable,
           RecentHistoryProvider recentHistory, bool clearSavedHistoryOnReset,
           std::function<void(bool)> setClearSavedHistoryOnReset)
    : window_(window),
      informationText_(new QLabel(&information_)),
      history_(new HistoryMenu(tr("History"), tr("No recent results"), menu_,
                               std::move(recentHistory))),
      icon_(calculatorIcon(), this)
{
    // This dialog is independent of the calculator, which can be hidden.
    // In particular, closing it must not quit a tray-resident instance.
    information_.setAttribute(Qt::WA_QuitOnClose, false);
    informationText_->setObjectName(QStringLiteral("trayInformationText"));
    informationText_->setTextFormat(Qt::PlainText);

    auto* repositoryLink = new QLabel(&information_);
    repositoryLink->setObjectName(QStringLiteral("repositoryLink"));
    repositoryLink->setTextFormat(Qt::RichText);
    repositoryLink->setText(
        QStringLiteral("<a href=\"%1\">%1</a>").arg(QString::fromLatin1(repositoryUrl)));
    repositoryLink->setTextInteractionFlags(Qt::TextBrowserInteraction);
    repositoryLink->setOpenExternalLinks(true);

    auto* layout = new QVBoxLayout(&information_);
    layout->addWidget(informationText_);
    layout->addWidget(repositoryLink, 0, Qt::AlignLeft);
    auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok, &information_);
    layout->addWidget(buttons);
    connect(buttons, &QDialogButtonBox::accepted, &information_, &QDialog::accept);

    menu_.addAction(tr("About"), this, &Tray::showAbout);
    auto* configuration = menu_.addMenu(tr("Configuration"));
    auto* clearHistory = configuration->addAction(tr("Also clear saved history with AC / Delete"));
    clearHistory->setCheckable(true);
    clearHistory->setChecked(clearSavedHistoryOnReset);
    clearHistory->setEnabled(static_cast<bool>(setClearSavedHistoryOnReset));
    connect(clearHistory, &QAction::triggered, this,
            [setClearSavedHistoryOnReset = std::move(setClearSavedHistoryOnReset)](bool enabled) {
                if (setClearSavedHistoryOnReset) {
                    setClearSavedHistoryOnReset(enabled);
                }
            });
    menu_.addMenu(history_);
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

Tray::Tray(CalculatorWindow& window, std::function<bool()> isAvailable,
           RecentResultsProvider recentResults)
    : Tray(window, std::move(isAvailable), [recentResults = std::move(recentResults)] {
          QList<HistoryEntry> entries;
          if (recentResults) {
              const auto results = recentResults();
              entries.reserve(results.size());
              for (const auto& result : results) {
                  entries.append(HistoryEntry{std::nullopt, result});
              }
          }
          return entries;
      })
{}

Tray::~Tray()
{
    window_.setHideOnDismiss({});
}

void Tray::refreshVisibleHistory()
{
    if (history_->isVisible()) {
        history_->refresh();
    }
}

void Tray::showAbout()
{
    const auto version = QStringLiteral(SUMSHADE_BUILD_VERSION);
    const auto build = version.isEmpty() ? tr("Development build") : tr("Version %1").arg(version);
    const bool overOverlay = window_.isVisible() &&
                             window_.windowFlags().testFlag(Qt::WindowStaysOnTopHint);
    information_.setWindowFlag(Qt::WindowStaysOnTopHint, overOverlay);
    information_.setWindowTitle(tr("About Sumshade"));
    informationText_->setText(QStringLiteral("Sumshade\n%1").arg(build));
    information_.adjustSize();
    information_.show();
    information_.raise();
    information_.activateWindow();
}

}  // namespace sumshade
