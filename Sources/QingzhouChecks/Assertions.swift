import Foundation
import os

// 此测试程序不依赖完整 Xcode，在 Command Line Tools 环境下执行同一组行为断言。
class CheckCase {
    func setUpWithError() throws {}
    func tearDownWithError() throws {}
}
enum CheckHarness {
    private static let counts = OSAllocatedUnfairLock(initialState: (assertions: 0, failures: 0, scenarios: 0))
    static var assertions: Int { counts.withLock { $0.assertions } }
    static var failures: Int { counts.withLock { $0.failures } }
    static var scenarios: Int { counts.withLock { $0.scenarios } }
    static func recordAssertion() { counts.withLock { $0.assertions += 1 } }
    static func recordScenario() { counts.withLock { $0.scenarios += 1 } }
    static func failure(_ message: String, file: StaticString, line: UInt) {counts.withLock { $0.failures += 1 }; print("FAIL \(file):\(line) \(message)")}
}
func expectEqual<T:Equatable>(_ a:@autoclosure () throws -> T,_ b:@autoclosure () throws -> T,_ message:String = "",file:StaticString = #filePath,line:UInt = #line) {
    CheckHarness.recordAssertion()
    do {if try a() != b() {CheckHarness.failure("值不相等 " + message,file:file,line:line)}} catch {CheckHarness.failure("断言抛出错误",file:file,line:line)}
}
func expectTrue(_ value:@autoclosure () throws -> Bool,_ message:String = "",file:StaticString = #filePath,line:UInt = #line) {
    CheckHarness.recordAssertion(); do {if try !value() {CheckHarness.failure("条件不成立 " + message,file:file,line:line)}} catch {CheckHarness.failure("断言抛出错误",file:file,line:line)}
}
func expectFalse(_ value:@autoclosure () throws -> Bool,_ message:String = "",file:StaticString = #filePath,line:UInt = #line) {expectTrue(try !value(),message,file:file,line:line)}
func expectNil<T>(_ value:@autoclosure () throws -> T?,file:StaticString = #filePath,line:UInt = #line) {expectTrue(try value() == nil,file:file,line:line)}
func expectThrows<T>(_ value:@autoclosure () throws -> T,_ message:String = "",file:StaticString = #filePath,line:UInt = #line,_ inspect:((Error) -> Void)? = nil) {
    CheckHarness.recordAssertion(); do {_ = try value();CheckHarness.failure("预期错误未发生 " + message,file:file,line:line)} catch {inspect?(error)}
}
func expectAtMost<T:Comparable>(_ a:@autoclosure () throws -> T,_ b:@autoclosure () throws -> T,file:StaticString = #filePath,line:UInt = #line) {expectTrue(try a() <= b(),file:file,line:line)}
