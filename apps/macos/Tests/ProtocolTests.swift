import XCTest
import Foundation
@testable import CantoneseCaptionMac

// Fixture/unit tests only. No services, device capture, app, or model is launched.
// NOT RUN on this Windows host: no Swift compiler/macOS SDK.
final class ProtocolTests: XCTestCase {
    func testGoldenHeaderAndLittleEndianPayload() throws {
        let frame = try Cav1.encode(epoch: 0x01020304, sequence: 0x0102030405060708, pts: 0x1112131415161718, pcm: Data([0x00, 0x80, 0xff, 0x7f]))
        XCTAssertEqual(Array(frame.prefix(40)), [0x43,0x41,0x56,0x31,1,0,0,40,1,2,3,4,1,2,3,4,5,6,7,8,0x11,0x12,0x13,0x14,0x15,0x16,0x17,0x18,0,0,0,2,0,0,0,4,0,0,0,0])
        XCTAssertEqual(Array(frame.suffix(4)), [0,0x80,0xff,0x7f])
    }
    func testInvalidPayloadRejected() {
        for data in [Data(), Data([1]), Data(repeating: 0, count: 6402)] { XCTAssertThrowsError(try Cav1.encode(epoch: 1, sequence: 0, pts: 0, pcm: data)) }
    }
    func testFreshContinuityAndShortTail() throws {
        var ledger = Cav1Ledger(epoch: 7); try ledger.markReady(creditMS: 2000)
        try ledger.append(Data(repeating: 0, count: 640)); try ledger.append(Data([1,2]))
        let first = try XCTUnwrap(ledger.takeNext(now: Date())), tail = try XCTUnwrap(ledger.takeNext(now: Date()))
        XCTAssertEqual(first.seq, 0); XCTAssertEqual(first.pts, 0); XCTAssertEqual(tail.seq, 1); XCTAssertEqual(tail.pts, 320); XCTAssertEqual(tail.endPTS, 321)
        XCTAssertFalse(ledger.isDrained)
        try ledger.acknowledge(sequence: 1, pts: 321, epoch: 7, creditMS: 2000)
        XCTAssertTrue(ledger.isDrained); XCTAssertEqual(ledger.bufferedSamples, 0)
    }
    func testAudioBeforeReadyAndDuplicateReadyRejected() throws {
        var ledger = Cav1Ledger(epoch: 7)
        XCTAssertThrowsError(try ledger.append(Data(repeating: 0, count: 640)))
        try ledger.markReady(creditMS: 2000); XCTAssertThrowsError(try ledger.markReady(creditMS: 2000))
    }
    func testTwelveSecondBoundIncludesInFlight() throws {
        var ledger = Cav1Ledger(epoch: 7); try ledger.markReady(creditMS: 2000)
        for _ in 0..<600 { try ledger.append(Data(repeating: 0, count: 640)) }
        XCTAssertNotNil(ledger.takeNext(now: Date())); XCTAssertEqual(ledger.bufferedSamples, 192000)
        XCTAssertThrowsError(try ledger.append(Data([0,0])))
    }
    func testCreditIsSnapshotMinusNotYetAccountedFrames() throws {
        var ledger = Cav1Ledger(epoch: 7); try ledger.markReady(creditMS: 40)
        for _ in 0..<4 { try ledger.append(Data(repeating: 0, count: 640)) }
        XCTAssertNotNil(ledger.takeNext(now: Date())); XCTAssertNotNil(ledger.takeNext(now: Date())); XCTAssertNil(ledger.takeNext(now: Date()))
        try ledger.acknowledge(sequence: 0, pts: 320, epoch: 7, creditMS: 20)
        XCTAssertNil(ledger.takeNext(now: Date())) // Remaining sent seq1 consumes this snapshot's credit.
        try ledger.updateCredit(40, watermark: 0, pts: 320)
        XCTAssertNotNil(ledger.takeNext(now: Date())); XCTAssertNil(ledger.takeNext(now: Date()))
    }
    func testAckRangeEpochAndPtsValidation() throws {
        var ledger = Cav1Ledger(epoch: 7); try ledger.markReady(creditMS: 2000)
        try ledger.append(Data(repeating: 0, count: 640)); _ = ledger.takeNext(now: Date())
        XCTAssertThrowsError(try ledger.acknowledge(sequence: 1, pts: 320, epoch: 7, creditMS: 2000))
        XCTAssertThrowsError(try ledger.acknowledge(sequence: 0, pts: 321, epoch: 7, creditMS: 2000))
        XCTAssertThrowsError(try ledger.acknowledge(sequence: 0, pts: 320, epoch: 8, creditMS: 2000))
    }
    func testJSONUnsignedScalarsAreNotLossyDoubles() throws {
        XCTAssertEqual(try WireJSON.decimal(["seq": "18446744073709551615"], "seq"), UInt64.max)
        let invalid: [Any] = [0, "01", "-1", "18446744073709551616"]
        for value in invalid { XCTAssertThrowsError(try WireJSON.decimal(["seq": value], "seq")) }
        XCTAssertThrowsError(try WireJSON.integer(["epoch": true], "epoch", range: 0...100))
    }
    func testOriginCannotRedirectCredentialsOrAcceptRemoteHTTP() throws {
        for value in ["http://example.com", "https://u:p@example.com", "https://example.com/path", "https://example.com?token=x", "https://example.com#x"] { XCTAssertThrowsError(try NativeOrigin(value)) }
        let origin = try NativeOrigin("https://example.com")
        XCTAssertEqual(try origin.streamURL(path: "/v1/streams").absoluteString, "wss://example.com/v1/streams")
        XCTAssertThrowsError(try origin.streamURL(path: "https://other.example/v1/streams"))
    }
}
