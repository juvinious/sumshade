#include "session.hpp"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSaveFile>

#include <cmath>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <utility>

namespace sumshade {
namespace {

using State = calc::Calculator::State;
using Operation = calc::Calculator::Operation;

constexpr int legacyFormatVersion = 1;
constexpr int formatVersion = 2;
const auto fileName = QStringLiteral("session.json");
const auto stateNamespace = QStringLiteral("sumshade");
const auto clearHistoryPreferenceKey = QStringLiteral("clearSavedHistoryOnReset");

template <typename Enum>
using EnumName = std::pair<Enum, const char*>;

constexpr EnumName<State> stateNames[] = {
    {State::Value, "value"},
    {State::Entry, "entry"},
    {State::AwaitingOperand, "awaiting-operand"},
    {State::Error, "error"},
};

constexpr EnumName<Operation> operationNames[] = {
    {Operation::None, "none"},
    {Operation::Add, "add"},
    {Operation::Subtract, "subtract"},
    {Operation::Multiply, "multiply"},
    {Operation::Divide, "divide"},
};

template <typename Enum, std::size_t Size>
QString encodeEnum(Enum value, const EnumName<Enum> (&names)[Size]) {
    for (const auto& [member, name] : names) {
        if (value == member) {
            return QString::fromLatin1(name);
        }
    }
    return {};
}

template <typename Enum, std::size_t Size>
bool decodeEnum(const QJsonValue& value, const EnumName<Enum> (&names)[Size], Enum& out) {
    const auto text = value.toString();
    for (const auto& [member, name] : names) {
        if (text == QLatin1String(name)) {
            out = member;
            return true;
        }
    }
    return false;
}

QString defaultStateDirectory() {
    const auto xdgStateHome = qEnvironmentVariable("XDG_STATE_HOME");
    // On Linux an absolute filesystem path starts with '/'. In particular,
    // Qt resource paths and relative XDG paths are not state directories.
    const QDir stateHome(xdgStateHome.startsWith(QLatin1Char('/'))
                             ? xdgStateHome
                             : QDir::home().filePath(QStringLiteral(".local/state")));
    return stateHome.filePath(stateNamespace);
}

std::string encodeValue(long double value) {
    // JSON numbers in Qt do not provide long double precision.
    std::ostringstream output;
    output.imbue(std::locale::classic());
    output << std::setprecision(std::numeric_limits<long double>::max_digits10) << value;
    return output.str();
}

bool decodeValue(const QJsonValue& encoded, long double& value) {
    const auto text = encoded.toString().toStdString();
    std::istringstream input(text);
    input.imbue(std::locale::classic());
    // The canonical spelling also rejects partially parsed or underflowed values.
    return (input >> value) && std::isfinite(value) && encodeValue(value) == text;
}

bool validResultText(const QString& text) {
    // History is display-only text, never an input to the calculator. Validate
    // its numeric shape without parsing the rounded text back into a number.
    // Fixed notation can have three leading fractional zeros and 15 significant digits.
    static const QRegularExpression number(QStringLiteral(
        R"(\A-?(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,18})?(?:e[+-][0-9]{2,5})?\z)"));
    return number.match(text).hasMatch();
}

bool decodeSnapshot(const QJsonObject& state, int version, calc::Calculator::Snapshot& snapshot) {
    if (!decodeEnum(state.value(QStringLiteral("state")), stateNames, snapshot.state) ||
        !decodeEnum(state.value(QStringLiteral("pending")), operationNames, snapshot.pending) ||
        !decodeValue(state.value(QStringLiteral("value")), snapshot.value)) {
        return false;
    }
    snapshot.display = state.value(QStringLiteral("display")).toString().toStdString();
    if (version == legacyFormatVersion) {
        // The core upgrades a legacy snapshot with only one pending operator.
        return true;
    }

    const auto encodedPrefix = state.value(QStringLiteral("prefix"));
    if (!encodedPrefix.isArray()) {
        return false;
    }
    const auto prefix = encodedPrefix.toArray();
    if (snapshot.pending != Operation::None && prefix.isEmpty()) {
        return false;
    }
    snapshot.prefix.reserve(prefix.size());
    for (const auto& value : prefix) {
        const auto operand = value.toObject();
        const auto text = operand.value(QStringLiteral("text")).toString();
        Operation followedBy;
        if (text.isEmpty() ||
            !decodeEnum(operand.value(QStringLiteral("followedBy")), operationNames, followedBy)) {
            return false;
        }
        snapshot.prefix.push_back({text.toStdString(), followedBy});
    }
    return true;
}

bool decodeHistory(const QJsonArray& history, int version, QList<HistoryEntry>& entries) {
    if (history.size() > Session::historyLimit) {
        return false;
    }
    // Expressions are display-only, like results. Check the core's character
    // set without parsing the arithmetic or changing any of the stored text.
    static const QRegularExpression expressionText(QStringLiteral(R"(\A[0-9e.+*/-]+\z)"));
    for (const auto& value : history) {
        HistoryEntry entry;
        if (version == legacyFormatVersion) {
            entry.result = value.toString();
        } else {
            const auto record = value.toObject();
            entry.result = record.value(QStringLiteral("result")).toString();
            const auto expression = record.value(QStringLiteral("expression"));
            if (!expression.isUndefined()) {
                const auto text = expression.toString();
                if (!expressionText.match(text).hasMatch()) {
                    return false;
                }
                entry.expression = text;
            }
        }
        if (!validResultText(entry.result)) {
            return false;
        }
        entries.append(std::move(entry));
    }
    return true;
}

} // namespace

Session::Session() : Session(defaultStateDirectory()) {}

Session::Session(QString stateDirectory) : stateDirectory_(std::move(stateDirectory)) {}

bool Session::load() {
    calculator_ = calc::Calculator{};
    recentHistory_.clear();
    clearSavedHistoryOnReset_ = false;
    if (!stateDirectory_.startsWith(QLatin1Char('/'))) {
        return false;
    }

    QFile file(QDir(stateDirectory_).filePath(fileName));
    if (!QFileInfo(file).isFile() || !file.open(QIODevice::ReadOnly)) {
        return false;
    }
    // A history count limit no longer bounds the bytes: each saved expression
    // can be long. Don't discard a session just because it exceeds the old
    // result-only file size limit.
    const auto data = file.readAll();
    if (file.error() != QFileDevice::NoError) {
        return false;
    }
    const auto root = QJsonDocument::fromJson(data).object();
    const int version = root.value(QStringLiteral("version")).toInt(-1);
    if (version != legacyFormatVersion && version != formatVersion) {
        return false;
    }
    const auto state = root.value(QStringLiteral("calculator"));
    const auto historyKey = version == legacyFormatVersion ? QStringLiteral("recentResults")
                                                           : QStringLiteral("recentHistory");
    const auto history = root.value(historyKey);
    calc::Calculator::Snapshot snapshot{};
    QList<HistoryEntry> entries;
    if (!state.isObject() || !history.isArray() ||
        !decodeSnapshot(state.toObject(), version, snapshot) ||
        !decodeHistory(history.toArray(), version, entries) || !calculator_.restore(snapshot)) {
        return false;
    }
    recentHistory_ = std::move(entries);
    // This optional field does not change the calculator or history formats.
    // Missing or non-boolean values leave history clearing off.
    clearSavedHistoryOnReset_ = root.value(clearHistoryPreferenceKey).toBool();
    return true;
}

bool Session::setClearSavedHistoryOnReset(bool enabled) {
    clearSavedHistoryOnReset_ = enabled;
    return save();
}

bool Session::afterKey(calc::Key key) {
    if (key == calc::Key::Clear) {
        if (clearSavedHistoryOnReset_) {
            recentHistory_.clear();
        }
    } else if (const auto& completion = calculator_.completion()) {
        if (recentHistory_.size() == historyLimit) {
            recentHistory_.removeFirst();
        }
        recentHistory_.append(HistoryEntry{QString::fromStdString(completion->expression),
                                           QString::fromStdString(completion->result)});
    }
    return save();
}

bool Session::save() const {
    if (!stateDirectory_.startsWith(QLatin1Char('/')) || !QDir().mkpath(stateDirectory_)) {
        return false;
    }
    const auto snapshot = calculator_.snapshot();
    QJsonArray prefix;
    for (const auto& operand : snapshot.prefix) {
        prefix.append(QJsonObject{
            {QStringLiteral("text"), QString::fromStdString(operand.text)},
            {QStringLiteral("followedBy"), encodeEnum(operand.followedBy, operationNames)},
        });
    }
    const QJsonObject state{
        {QStringLiteral("state"), encodeEnum(snapshot.state, stateNames)},
        {QStringLiteral("pending"), encodeEnum(snapshot.pending, operationNames)},
        {QStringLiteral("display"), QString::fromStdString(snapshot.display)},
        {QStringLiteral("value"), QString::fromStdString(encodeValue(snapshot.value))},
        {QStringLiteral("prefix"), prefix},
    };
    QJsonArray history;
    for (const auto& entry : recentHistory_) {
        QJsonObject record{{QStringLiteral("result"), entry.result}};
        if (entry.expression) {
            record.insert(QStringLiteral("expression"), *entry.expression);
        }
        history.append(record);
    }
    const QJsonObject root{
        {QStringLiteral("version"), formatVersion},
        {QStringLiteral("calculator"), state},
        {QStringLiteral("recentHistory"), history},
        {clearHistoryPreferenceKey, clearSavedHistoryOnReset_},
    };
    const auto data = QJsonDocument(root).toJson(QJsonDocument::Compact);

    QSaveFile file(QDir(stateDirectory_).filePath(fileName));
    file.setDirectWriteFallback(false);
    return file.open(QIODevice::WriteOnly) && file.write(data) == data.size() && file.commit();
}

} // namespace sumshade
