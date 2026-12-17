#pragma once

#include <optional>

#include <QString>

namespace sumshade {

struct HistoryEntry {
    // Legacy entries have no expression. Both strings are exact display text,
    // not menu previews or values to be parsed again.
    std::optional<QString> expression;
    QString result;
};

}  // namespace sumshade
