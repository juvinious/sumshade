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

constexpr int formatVersion = 1;
constexpr qint64 maxFileBytes = 8192;
const auto fileName = QStringLiteral("session.json");
// Keep reading and writing QuickCalc's v1 session in place, regardless of Qt identity.
const auto stateNamespace = QStringLiteral("quickcalc");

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

} // namespace

Session::Session() : Session(defaultStateDirectory()) {}

Session::Session(QString stateDirectory) : stateDirectory_(std::move(stateDirectory)) {}

bool Session::load() {
    calculator_ = calc::Calculator{};
    recentResults_.clear();
    if (!stateDirectory_.startsWith(QLatin1Char('/'))) {
        return false;
    }

    QFile file(QDir(stateDirectory_).filePath(fileName));
    if (!QFileInfo(file).isFile() || !file.open(QIODevice::ReadOnly)) {
        return false;
    }
    const auto data = file.read(maxFileBytes + 1);
    if (file.error() != QFileDevice::NoError || data.size() > maxFileBytes) {
        return false;
    }
    const auto root = QJsonDocument::fromJson(data).object();
    if (root.value(QStringLiteral("version")).toInt(-1) != formatVersion ||
        !root.value(QStringLiteral("calculator")).isObject() ||
        !root.value(QStringLiteral("recentResults")).isArray()) {
        return false;
    }

    const auto state = root.value(QStringLiteral("calculator")).toObject();
    calc::Calculator::Snapshot snapshot{};
    if (!decodeEnum(state.value(QStringLiteral("state")), stateNames, snapshot.state) ||
        !decodeEnum(state.value(QStringLiteral("pending")), operationNames, snapshot.pending) ||
        !decodeValue(state.value(QStringLiteral("value")), snapshot.value)) {
        return false;
    }
    snapshot.display = state.value(QStringLiteral("display")).toString().toStdString();

    const auto history = root.value(QStringLiteral("recentResults")).toArray();
    if (history.size() > historyLimit) {
        return false;
    }
    QStringList results;
    for (const auto& entry : history) {
        const auto text = entry.toString();
        if (!validResultText(text)) {
            return false;
        }
        results.append(text);
    }
    if (!calculator_.restore(snapshot)) {
        return false;
    }
    recentResults_ = std::move(results);
    return true;
}

bool Session::afterKey(calc::Key key) {
    if (key == calc::Key::Clear) {
        recentResults_.clear();
    } else if (calculator_.completedCalculation()) {
        if (recentResults_.size() == historyLimit) {
            recentResults_.removeFirst();
        }
        recentResults_.append(QString::fromStdString(calculator_.display()));
    }
    return save();
}

bool Session::save() const {
    if (!stateDirectory_.startsWith(QLatin1Char('/')) || !QDir().mkpath(stateDirectory_)) {
        return false;
    }
    const auto snapshot = calculator_.snapshot();
    const QJsonObject state{
        {QStringLiteral("state"), encodeEnum(snapshot.state, stateNames)},
        {QStringLiteral("pending"), encodeEnum(snapshot.pending, operationNames)},
        {QStringLiteral("display"), QString::fromStdString(snapshot.display)},
        {QStringLiteral("value"), QString::fromStdString(encodeValue(snapshot.value))},
    };
    const QJsonObject root{
        {QStringLiteral("version"), formatVersion},
        {QStringLiteral("calculator"), state},
        {QStringLiteral("recentResults"), QJsonArray::fromStringList(recentResults_)},
    };
    const auto data = QJsonDocument(root).toJson(QJsonDocument::Compact);

    QSaveFile file(QDir(stateDirectory_).filePath(fileName));
    file.setDirectWriteFallback(false);
    return file.open(QIODevice::WriteOnly) && file.write(data) == data.size() && file.commit();
}

} // namespace sumshade
