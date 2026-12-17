#pragma once

#include <QList>

#include "app/history_entry.hpp"
#include "core/calculator.hpp"

namespace sumshade {

class Session {
public:
    static constexpr int historyLimit = 32;

    Session();
    // An explicit state directory must be an absolute filesystem path.
    explicit Session(QString stateDirectory);

    // Restore before constructing the window. Missing or invalid data leaves
    // the calculator, history and preferences at their defaults and returns false.
    bool load();
    calc::Calculator& calculator() { return calculator_; }

    bool clearSavedHistoryOnReset() const { return clearSavedHistoryOnReset_; }
    // Apply immediately and save without changing the calculator or history.
    // A failed write returns false without undoing the preference change.
    bool setClearSavedHistoryOnReset(bool enabled);

    // Call once, immediately after calculator().press(key). A failed write
    // returns false without rolling back the in-memory state or history.
    bool afterKey(calc::Key key);
    // Oldest first; legacy records retain only their original result text.
    const QList<HistoryEntry>& recentHistory() const { return recentHistory_; }

private:
    bool save() const;

    QString stateDirectory_;
    calc::Calculator calculator_;
    QList<HistoryEntry> recentHistory_;
    bool clearSavedHistoryOnReset_ = false;
};

} // namespace sumshade
