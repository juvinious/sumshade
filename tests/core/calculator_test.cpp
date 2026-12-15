#include "calculator.hpp"

#include <initializer_list>
#include <iostream>
#include <limits>
#include <locale>

namespace {

using calc::Calculator;
using K = calc::Key;

int failures = 0;

void expect(Calculator& calculator, const char* label,
            std::initializer_list<K> keys, const char* expected) {
    for (const auto key : keys) {
        calculator.press(key);
    }
    if (calculator.display() != expected) {
        ++failures;
        std::cerr << label << ": expected '" << expected << "', got '"
                  << calculator.display() << "'\n";
    }
}

void expect(const char* label, std::initializer_list<K> keys,
            const char* expected) {
    Calculator calculator;
    expect(calculator, label, keys, expected);
}

void expectCalculation(Calculator& calculator, const char* label,
                       std::initializer_list<K> keys, const char* expectedValue,
                       const char* expectedCalculation) {
    expect(calculator, label, keys, expectedValue);
    const auto shown = calculator.calculationDisplay();
    if (shown != expectedCalculation) {
        ++failures;
        std::cerr << label << ": expected calculation '" << expectedCalculation
                  << "', got '" << shown << "'\n";
    }
}

void testArithmetic() {
    expect("initial display", {}, "0");
    expect("integer addition", {K::Digit1, K::Digit2, K::Add, K::Digit8, K::Equals},
           "20");
    expect("integer subtraction", {K::Digit3, K::Subtract, K::Digit9, K::Equals},
           "-6");
    expect("integer multiplication", {K::Digit7, K::Multiply, K::Digit6, K::Equals},
           "42");
    expect("integer division", {K::Digit8, K::Divide, K::Digit2, K::Equals}, "4");
    expect("fraction from integers", {K::Digit5, K::Divide, K::Digit2, K::Equals},
           "2.5");

    expect("decimal addition", {K::Decimal, K::Digit1, K::Add,
                                K::Decimal, K::Digit2, K::Equals}, "0.3");
    expect("decimal subtraction", {K::Digit5, K::Decimal, K::Digit2, K::Digit5,
                                   K::Subtract, K::Digit1, K::Decimal, K::Digit5,
                                   K::Equals}, "3.75");
    expect("decimal multiplication", {K::Digit1, K::Decimal, K::Digit2, K::Multiply,
                                      K::Decimal, K::Digit5, K::Equals}, "0.6");
    expect("decimal division", {K::Digit7, K::Decimal, K::Digit5, K::Divide,
                                K::Decimal, K::Digit2, K::Digit5, K::Equals}, "30");
    expect("negative zero display", {K::Subtract, K::Digit1, K::Multiply,
                                     K::Digit0, K::Equals}, "0");
}

void testEntryEditing() {
    Calculator calculator;
    expect(calculator, "leading zeroes", {K::Digit0, K::Digit0, K::Digit4}, "4");
    expect(calculator, "trailing decimal point", {K::Decimal}, "4.");
    expect(calculator, "duplicate decimal point", {K::Digit2, K::Decimal, K::Digit5},
           "4.25");
    expect(calculator, "backspace removes digits", {K::Backspace, K::Backspace}, "4.");
    expect(calculator, "backspace removes decimal point", {K::Backspace}, "4");
    expect(calculator, "backspace removes final digit", {K::Backspace}, "0");
    expect(calculator, "backspace on zero", {K::Backspace}, "0");
    expect(calculator, "decimal can be entered again", {K::Decimal, K::Digit3}, "0.3");
    expect(calculator, "edit right-hand entry", {K::Add, K::Digit5, K::Backspace,
                                                K::Decimal, K::Digit4, K::Equals},
           "0.7");
    expect("equals accepts a trailing decimal", {K::Digit4, K::Decimal, K::Equals},
           "4");

    expect(calculator, "entry length is bounded",
           {K::Digit1, K::Digit2, K::Digit3, K::Digit4, K::Digit5, K::Digit6,
            K::Digit7, K::Digit8, K::Digit9, K::Digit0, K::Digit1, K::Digit2,
            K::Digit3, K::Digit4, K::Decimal, K::Digit5, K::Digit6}, "12345678901234.5");
    expect(calculator, "backspace makes room for another digit", {K::Backspace, K::Digit6},
           "12345678901234.6");
}

void testOperationSequencing() {
    expect("evaluate from left to right",
           {K::Digit2, K::Add, K::Digit3, K::Multiply, K::Digit4, K::Equals}, "20");
    expect("replace a pending operator",
           {K::Digit2, K::Multiply, K::Add, K::Digit3, K::Equals}, "5");

    Calculator calculator;
    expect(calculator, "backspace leaves pending left operand alone",
           {K::Digit1, K::Digit6, K::Divide, K::Backspace}, "16");
    expect(calculator, "equals without right operand leaves value alone", {K::Equals},
           "16");
    expect(calculator, "equals cancels pending operator", {K::Digit5, K::Equals}, "5");
    expect(calculator, "operator after equals uses the result",
           {K::Add, K::Digit3, K::Equals}, "8");
    expect(calculator, "repeated equals and backspace leave result alone",
           {K::Equals, K::Backspace}, "8");
    expect(calculator, "decimal after equals starts fresh", {K::Decimal, K::Digit4}, "0.4");
    expect(calculator, "digit after equals starts fresh", {K::Equals, K::Digit7}, "7");
    expect(calculator, "non-terminating result is rounded for display",
           {K::Clear, K::Digit1, K::Divide, K::Digit3, K::Equals}, "0.333333333333333");
    expect(calculator, "continued arithmetic uses the unrounded value",
           {K::Multiply, K::Digit3, K::Equals}, "1");
}

void testClearAndErrors() {
    Calculator calculator;
    expectCalculation(calculator, "clear discards both operands and the operator",
                      {K::Digit8, K::Multiply, K::Digit9, K::Decimal, K::Clear}, "0", "0");
    expect(calculator, "equals after clear uses only new entry", {K::Digit4, K::Equals}, "4");
    expectCalculation(calculator, "division by decimal zero",
                      {K::Divide, K::Digit0, K::Decimal, K::Digit0, K::Equals}, "Error", "Error");
    expect(calculator, "error persists until clear", {K::Backspace, K::Digit3, K::Add}, "Error");
    expect(calculator, "clear recovers from division by zero", {K::Clear}, "0");
    expect(calculator, "fresh calculation after recovery",
           {K::Digit6, K::Divide, K::Digit3, K::Equals}, "2");
    expect(calculator, "division by zero when chaining", {K::Divide, K::Digit0, K::Add}, "Error");
    expect(calculator, "clear discards failed chain", {K::Clear, K::Digit3, K::Equals}, "3");

    // Multiply by 10^14 until the result exceeds long double's range.
    for (int i = 0; i <= std::numeric_limits<long double>::max_exponent10 / 14; ++i) {
        calculator.press(K::Multiply);
        calculator.press(K::Digit1);
        for (int j = 0; j < 14; ++j) {
            calculator.press(K::Digit0);
        }
        calculator.press(K::Equals);
    }
    expect(calculator, "numeric overflow", {}, "Error");
}

void check(bool condition, const char* label) {
    if (!condition) {
        ++failures;
        std::cerr << label << '\n';
    }
}

void testCalculationDisplay() {
    Calculator calculator;
    expectCalculation(calculator, "initial value", {}, "0", "0");
    expectCalculation(calculator, "typing the left operand", {K::Digit2}, "2", "2");
    expectCalculation(calculator, "addition awaiting an operand", {K::Add}, "2", "2+");
    check(!calculator.completedCalculation(), "displaying a pending operator isn't completion");
    expectCalculation(calculator, "typing the right operand", {K::Digit3}, "3", "2+3");
    expectCalculation(calculator, "trailing decimal in the right operand", {K::Decimal},
                      "3.", "2+3.");
    expectCalculation(calculator, "trailing zero in the right operand", {K::Digit0},
                      "3.0", "2+3.0");
    expectCalculation(calculator, "backspace the trailing zero", {K::Backspace}, "3.", "2+3.");
    expectCalculation(calculator, "backspace the decimal", {K::Backspace}, "3", "2+3");
    expectCalculation(calculator, "backspace the last digit", {K::Backspace}, "0", "2+0");
    expectCalculation(calculator, "chaining uses the intermediate result",
                      {K::Digit3, K::Multiply}, "5", "5*");
    check(calculator.completedCalculation(), "displaying a chain preserves completion");
    expectCalculation(calculator, "typing after chaining", {K::Digit4}, "4", "5*4");
    expectCalculation(calculator, "equals shows the left-to-right result", {K::Equals},
                      "20", "20");
    check(calculator.completedCalculation(), "displaying a result preserves completion");
    expectCalculation(calculator, "division awaiting an operand", {K::Divide}, "20", "20/");
    expectCalculation(calculator, "backspace while awaiting an operand", {K::Backspace},
                      "20", "20/");
    expectCalculation(calculator, "replace division with subtraction", {K::Subtract},
                      "20", "20-");
    expectCalculation(calculator, "equals cancels an operator without a right operand",
                      {K::Equals}, "20", "20");
}

void testSnapshot() {
    using State = Calculator::State;
    using Operation = Calculator::Operation;

    Calculator calculator;
    expect(calculator, "pending multiplication before snapshot",
           {K::Digit1, K::Divide, K::Digit3, K::Equals, K::Multiply}, "0.333333333333333");
    const auto awaiting = calculator.snapshot();
    check(awaiting.state == State::AwaitingOperand && awaiting.pending == Operation::Multiply &&
              awaiting.display == "0.333333333333333",
          "awaiting snapshot stores the left value and pending operator separately");

    Calculator resumed;
    check(resumed.restore(awaiting), "valid awaiting snapshot restores");
    expectCalculation(resumed, "restores a pending operator without a right operand", {},
                      "0.333333333333333", "0.333333333333333*");
    expectCalculation(resumed, "entry continues after restoring the pending operator",
                      {K::Digit3, K::Decimal}, "3.", "0.333333333333333*3.");
    const auto unfinished = resumed.snapshot();
    check(unfinished.state == State::Entry && unfinished.pending == Operation::Multiply &&
              unfinished.display == "3.",
          "entry snapshot stores the right entry and pending operator separately");

    Calculator restored;
    check(restored.restore(unfinished), "valid unfinished snapshot restores");
    expectCalculation(restored, "restores the operation with its trailing decimal", {},
                      "3.", "0.333333333333333*3.");
    expectCalculation(restored, "restores the unrounded accumulator and pending operation",
                      {K::Equals}, "1", "1");

    const auto result = restored.snapshot();
    const Calculator::Snapshot invalid[] = {
        {State::Value, Operation::Add, "1", 1},
        {State::AwaitingOperand, Operation::None, "1", 1},
        {State::AwaitingOperand, Operation::Add, "1+", 1},
        {State::Value, Operation::None, "3", 1},
        {State::Entry, Operation::Add, "1+2", 1},
        {State::Entry, Operation::Add, "01.2", 1},
        {State::Entry, Operation::Add, "1e2", 1},
        {State::Entry, Operation::Add, "1234567890123456", 1},
        {State::Error, Operation::None, "Error", 1},
        {State::Value, Operation::None, "1", std::numeric_limits<long double>::infinity()},
        {State::Entry, static_cast<Operation>(100), "1", 1},
        {static_cast<State>(100), Operation::None, "1", 1},
    };
    for (const auto& snapshot : invalid) {
        check(!restored.restore(snapshot), "rejects an invalid calculator snapshot");
    }
    expect(restored, "invalid restore leaves calculator unchanged", {}, "1");
    check(restored.snapshot().value == result.value, "invalid restore leaves accumulator unchanged");
}

void testCompletedCalculation() {
    Calculator calculator;
    expect(calculator, "bare entry", {K::Digit2, K::Equals}, "2");
    check(!calculator.completedCalculation(), "bare entry isn't a calculation");
    expect(calculator, "cancel pending operator", {K::Add, K::Equals}, "2");
    check(!calculator.completedCalculation(), "canceled operator isn't a calculation");
    expect(calculator, "evaluate while chaining", {K::Multiply, K::Digit3, K::Add}, "6");
    check(calculator.completedCalculation(), "chaining reports completed multiplication");
    expect(calculator, "add zero to an existing result", {K::Digit0, K::Equals}, "6");
    check(calculator.completedCalculation(),
          "a successful binary operation can leave the value unchanged");

    Calculator restored;
    check(restored.restore(calculator.snapshot()) && !restored.completedCalculation(),
          "restore does not report a new calculation");
    expect(calculator, "repeat equals", {K::Equals}, "6");
    check(!calculator.completedCalculation(), "completion notification applies only to the last press");
    expect(calculator, "fail while chaining", {K::Divide, K::Digit0, K::Add}, "Error");
    check(!calculator.completedCalculation(), "failed arithmetic isn't a calculation");
    expect(calculator, "clear after error", {K::Clear}, "0");
    check(!calculator.completedCalculation(), "clear isn't a calculation");
}

class CommaDecimal : public std::numpunct<char> {
    char do_decimal_point() const override { return ','; }
    char do_thousands_sep() const override { return '_'; }
    std::string do_grouping() const override { return "\3"; }
};

void testLocaleIndependence() {
    const std::locale commaLocale(std::locale::classic(), new CommaDecimal);
    const auto previous = std::locale::global(commaLocale);
    expect("decimal parsing and formatting ignore the global locale",
           {K::Digit1, K::Digit2, K::Digit3, K::Digit4, K::Decimal, K::Digit5, K::Add,
            K::Decimal, K::Digit7, K::Digit5, K::Equals}, "1235.25");
    std::locale::global(previous);
}

} // namespace

int main() {
    testArithmetic();
    testEntryEditing();
    testOperationSequencing();
    testClearAndErrors();
    testCalculationDisplay();
    testSnapshot();
    testCompletedCalculation();
    testLocaleIndependence();
    if (failures != 0) {
        std::cerr << failures << " calculator check(s) failed\n";
        return 1;
    }
    std::cout << "All calculator checks passed\n";
}
