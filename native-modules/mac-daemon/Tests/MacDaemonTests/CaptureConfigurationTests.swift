import CoreVideo
import ScreenCaptureKit
import Testing

@testable import MacDaemon

@Test func theStreamLeavesTheCursorOutSoThatMovingItChangesNoPixel() {
    let configuration = SCShareableContentCapture.configuration(width: 200, height: 100)

    #expect(!configuration.showsCursor)
    #expect(configuration.pixelFormat == kCVPixelFormatType_32BGRA)
    #expect((configuration.width, configuration.height) == (200, 100))
}

@Test func theStreamHasABufferToSpareBesideTheThreeTheDaemonMayHold() {
    let configuration = SCShareableContentCapture.configuration(width: 200, height: 100)

    #expect(configuration.queueDepth == 4)
}

@Test func theStreamDeliversNoMoreFramesThanTheScannerReads() {
    let configuration = SCShareableContentCapture.configuration(width: 200, height: 100)

    #expect(
        configuration.minimumFrameInterval.seconds == SCShareableContentCapture.frameIntervalSeconds)
}
