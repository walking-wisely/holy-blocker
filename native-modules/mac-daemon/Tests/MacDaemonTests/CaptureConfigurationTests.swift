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
