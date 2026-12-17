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
    expect("multiplication precedes addition",
           {K::Digit2, K::Add, K::Digit3, K::Multiply, K::Digit4, K::Equals}, "14");
    expect("division precedes subtraction",
           {K::Digit9, K::Subtract, K::Digit8, K::Divide, K::Digit2, K::Equals}, "5");
    expect("subtraction associates left to right",
           {K::Digit2, K::Digit0, K::Subtract, K::Digit5, K::Subtract, K::Digit3, K::Equals}, "12");
    expect("division associates left to right",
           {K::Digit4, K::Digit8, K::Divide, K::Digit4, K::Divide, K::Digit2, K::Equals}, "6");
    expect("division and multiplication have equal precedence",
           {K::Digit2, K::Digit4, K::Divide, K::Digit4, K::Multiply, K::Digit2, K::Equals}, "12");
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

void check(bool condition, const char* label) {
    if (!condition) {
        ++failures;
        std::cerr << label << '\n';
    }
}

void expectCompletion(const Calculator& calculator, const char* expression, const char* result) {
    const auto& completion = calculator.completion();
    check(calculator.completedCalculation() && completion &&
              completion->expression == expression && completion->result == result,
          "completion must contain the exact expression and formatted result");
}

void testClearAndErrors() {
    Calculator calculator;
    expectCalculation(calculator, "clear discards the entire expression",
                      {K::Digit8, K::Multiply, K::Digit9, K::Add, K::Digit1, K::Decimal, K::Clear},
                      "0", "0");
    check(calculator.snapshot().prefix.empty() && !calculator.completion(),
          "clear discards buffered operands and does not complete a calculation");
    expect(calculator, "equals after clear uses only new entry", {K::Digit4, K::Equals}, "4");
    expectCalculation(calculator, "division by zero remains editable before equals",
                      {K::Divide, K::Digit0, K::Decimal, K::Digit0, K::Add, K::Digit2},
                      "2", "4/0.0+2");
    check(!calculator.completion(), "chaining after zero divisor does not evaluate");
    expectCalculation(calculator, "division by zero on equals", {K::Equals}, "Error", "Error");
    check(calculator.snapshot().prefix.empty() && !calculator.completion(),
          "failure discards buffered operands and does not complete a calculation");
    expect(calculator, "error persists until clear", {K::Backspace, K::Digit3, K::Add}, "Error");
    expect(calculator, "clear recovers from division by zero", {K::Clear}, "0");
    expect(calculator, "fresh calculation after recovery",
           {K::Digit6, K::Divide, K::Digit3, K::Equals}, "2");
    expectCompletion(calculator, "6/3", "2");

    // Buffer enough factors of 10^14 to exceed long double's range on Equals.
    for (int i = 0; i <= std::numeric_limits<long double>::max_exponent10 / 14; ++i) {
        calculator.press(K::Multiply);
        calculator.press(K::Digit1);
        for (int j = 0; j < 14; ++j) {
            calculator.press(K::Digit0);
        }
    }
    expect(calculator, "overflowing chain before equals", {}, "100000000000000");
    check(!calculator.completion(), "overflowing chain must not complete on an operator");
    expect(calculator, "numeric overflow on equals", {K::Equals}, "Error");
    check(!calculator.completion(), "overflow does not complete a calculation");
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
    expectCalculation(calculator, "append a second operator without evaluating",
                      {K::Digit3, K::Multiply}, "3", "2+3*");
    expectCalculation(calculator, "backspace while awaiting an operand", {K::Backspace},
                      "3", "2+3*");
    expectCalculation(calculator, "replace only the trailing operator", {K::Divide},
                      "3", "2+3/");
    expectCalculation(calculator, "equals cancels only the trailing operator",
                      {K::Equals}, "3", "2+3");
    check(!calculator.completion(), "incomplete expression does not evaluate on equals");
    expectCalculation(calculator, "continue editing after cancellation",
                      {K::Backspace, K::Digit4}, "4", "2+4");
    expectCalculation(calculator, "evaluate the edited expression", {K::Equals}, "6", "6");
    expectCompletion(calculator, "2+4", "6");
}

void testFullExpression() {
    Calculator calculator;
    constexpr struct {
        K key;
        const char* operand;
        const char* expression;
    } input[] = {
        {K::Digit5, "5", "5"},
        {K::Add, "5", "5+"},
        {K::Digit5, "5", "5+5"},
        {K::Add, "5", "5+5+"},
        {K::Digit2, "2", "5+5+2"},
        {K::Digit0, "20", "5+5+20"},
        {K::Multiply, "20", "5+5+20*"},
        {K::Digit3, "3", "5+5+20*3"},
        {K::Digit0, "30", "5+5+20*30"},
    };
    for (const auto& step : input) {
        expectCalculation(calculator, step.expression, {step.key}, step.operand, step.expression);
        check(!calculator.completion(), "input before equals does not complete a calculation");
    }
    expectCalculation(calculator, "evaluate the full expression", {K::Equals}, "610", "610");
    expectCompletion(calculator, "5+5+20*30", "610");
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
    expectCalculation(restored, "restores the unrounded first operand and pending operation",
                      {K::Equals}, "1", "1");
    expectCompletion(restored, "0.333333333333333*3.", "1");

    Calculator legacy;
    check(legacy.restore({State::Entry, Operation::Multiply, "3.", unfinished.value}),
          "legacy single-operation snapshot restores without a prefix");
    expectCalculation(legacy, "restores the legacy full expression", {},
                      "3.", "0.333333333333333*3.");
    expect(legacy, "legacy snapshot also retains full numeric precision", {K::Equals}, "1");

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
    check(restored.snapshot().value == result.value, "invalid restore leaves result value unchanged");
    expectCompletion(restored, "0.333333333333333*3.", "1");
}

void testBufferedSnapshot() {
    using State = Calculator::State;
    using Operation = Calculator::Operation;

    Calculator calculator;
    expectCalculation(calculator, "pending expression preserves operand formatting",
                      {K::Digit5, K::Decimal, K::Digit0, K::Add,
                       K::Digit2, K::Decimal, K::Digit0, K::Digit0, K::Multiply},
                      "2.00", "5.0+2.00*");
    const auto awaiting = calculator.snapshot();
    check(awaiting.state == State::AwaitingOperand && awaiting.pending == Operation::Multiply &&
              awaiting.value == 5 && awaiting.prefix.size() == 2 &&
              awaiting.prefix[0].text == "5.0" && awaiting.prefix[0].followedBy == Operation::Add &&
              awaiting.prefix[1].text == "2.00" && awaiting.prefix[1].followedBy == Operation::Multiply,
          "snapshot retains the exact text, order, and operators of the pending operands");
    calculator.press(K::Clear);
    check(calculator.restore(awaiting), "restore full expression ending in an operator");
    expectCalculation(calculator, "restored expression can be extended",
                      {K::Digit4, K::Decimal}, "4.", "5.0+2.00*4.");
    const auto editing = calculator.snapshot();

    Calculator resumed;
    check(resumed.restore(editing), "restore full expression including the active entry");
    expectCalculation(resumed, "restored entry keeps its trailing point", {}, "4.", "5.0+2.00*4.");
    check(!resumed.completion(), "restoring a pending expression does not evaluate it");

    auto malformed = editing;
    malformed.prefix.front().text = "5+1";
    check(!resumed.restore(malformed), "reject embedded operators in buffered operand text");
    malformed = editing;
    malformed.prefix.front().text = "4.0";
    check(!resumed.restore(malformed), "reject first operand text inconsistent with numeric value");
    malformed = editing;
    malformed.prefix.back().text = "2.00e1";
    check(!resumed.restore(malformed), "reject non-entry spelling in later buffered operands");
    malformed = editing;
    malformed.prefix.front().followedBy = Operation::None;
    check(!resumed.restore(malformed), "reject a buffered operand without a following operator");
    malformed = editing;
    malformed.pending = Operation::Divide;
    check(!resumed.restore(malformed), "reject pending operator inconsistent with prefix");
    malformed = awaiting;
    malformed.display = "3";
    check(!resumed.restore(malformed), "reject awaiting display inconsistent with final operand");
    expectCalculation(resumed, "invalid snapshots leave restored expression intact", {},
                      "4.", "5.0+2.00*4.");

    expectCalculation(resumed, "evaluate restored expression", {K::Equals}, "13", "13");
    expectCompletion(resumed, "5.0+2.00*4.", "13");
    check(resumed.restore(resumed.snapshot()) && !resumed.completion(),
          "successful restoration clears the prior completion");
}

void testCompletedCalculation() {
    Calculator calculator;
    expect(calculator, "bare entry", {K::Digit2, K::Equals}, "2");
    check(!calculator.completedCalculation(), "bare entry isn't a calculation");
    expect(calculator, "cancel pending operator", {K::Add, K::Equals}, "2");
    check(!calculator.completedCalculation(), "canceled operator isn't a calculation");
    expect(calculator, "add zero to an existing result", {K::Add, K::Digit0, K::Equals}, "2");
    expectCompletion(calculator, "2+0", "2");
    expect(calculator, "repeat equals", {K::Equals}, "2");
    check(!calculator.completion(), "completion notification applies only to the last press");
    expect(calculator, "complete a new expression", {K::Multiply, K::Digit3, K::Equals}, "6");
    expectCompletion(calculator, "2*3", "6");
    expectCalculation(calculator, "operator starts from prior result", {K::Multiply}, "6", "6*");
    check(!calculator.completion(), "operator clears a prior completion");
    expect(calculator, "complete another expression", {K::Digit2, K::Equals}, "12");
    expectCompletion(calculator, "6*2", "12");
    expect(calculator, "clear after success", {K::Clear}, "0");
    check(!calculator.completion(), "clear discards a prior completion");
}

void testCompletionFormatting() {
    Calculator calculator;
    expect(calculator, "scientific notation for a small result",
           {K::Digit1, K::Divide, K::Digit1, K::Digit0, K::Digit0, K::Digit0,
            K::Digit0, K::Digit0, K::Equals}, "1e-05");
    expectCompletion(calculator, "1/100000", "1e-05");
    expectCalculation(calculator, "reuse a scientific result without splitting the exponent",
                      {K::Multiply, K::Digit2, K::Subtract, K::Digit1}, "1", "1e-05*2-1");
    expect(calculator, "evaluate with the scientific first operand", {K::Equals}, "-0.99998");
    expectCompletion(calculator, "1e-05*2-1", "-0.99998");
    expect(calculator, "continue from a negative result", {K::Multiply, K::Digit0, K::Equals}, "0");
    expectCompletion(calculator, "-0.99998*0", "0");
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
    testFullExpression();
    testSnapshot();
    testBufferedSnapshot();
    testCompletedCalculation();
    testCompletionFormatting();
    testLocaleIndependence();
    if (failures != 0) {
        std::cerr << failures << " calculator check(s) failed\n";
        return 1;
    }
    std::cout << "All calculator checks passed\n";
}
