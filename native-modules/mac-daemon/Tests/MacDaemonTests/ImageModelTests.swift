import Foundation
import Testing

@testable import MacDaemon

private let revision = "15b85477e4fd2000db76ae9aae0f89a72f95e2e3"

private func manifest(
    geometry: String = "tile-max-448", sexy: Double = 0.5, explicit: Double = 0.5,
    computeUnit: String = "neural-engine", revision: String = revision
) -> String {
    """
    {"model": "Freepik/nsfw_image_detector", "revision": "\(revision)", "geometry": "\(geometry)",
     "sexy_threshold": \(sexy), "explicit_threshold": \(explicit), "compute_unit": "\(computeUnit)"}
    """
}

private func withDirectory(_ body: (URL) throws -> Void) throws {
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("image-model-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    try body(directory)
}

private func write(_ text: String, _ name: String, in directory: URL) throws {
    try Data(text.utf8).write(to: directory.appendingPathComponent(name))
}

private func makeModel(in directory: URL) throws {
    try FileManager.default.createDirectory(
        at: directory.appendingPathComponent(ImageModel.compiledName),
        withIntermediateDirectories: true)
}

private func resolve(
    _ resources: URL, environment: [String: String] = [:], allowOverride: Bool = false
) -> ImageModel.Resolution {
    ImageModel.resolve(
        resources: resources, inputSize: 448, environment: environment,
        allowOverride: allowOverride)
}

private let override = [
    "HOLY_BLOCKER_IMAGE_THRESHOLD": "0", "HOLY_BLOCKER_IMAGE_SEXY_THRESHOLD": "0",
]

@Test func aSealedModelAndManifestTurnImageScanningOn() throws {
    try withDirectory { directory in
        try makeModel(in: directory)
        try write(manifest(), ImageModel.manifestName, in: directory)

        let expected = ImageModel.Settings(
            model: directory.appendingPathComponent(ImageModel.compiledName),
            sexyThreshold: 0.5, explicitThreshold: 0.5, computeUnit: .neuralEngine)
        #expect(resolve(directory) == .ready(expected))
    }
}

@Test func theEnvironmentCannotChangeAReleaseThreshold() throws {
    try withDirectory { directory in
        try makeModel(in: directory)
        try write(manifest(), ImageModel.manifestName, in: directory)

        guard case .ready(let settings) = resolve(directory, environment: override) else {
            Issue.record("not ready")
            return
        }
        #expect(settings.explicitThreshold == 0.5 && settings.sexyThreshold == 0.5)
    }
}

@Test func aDevelopmentBuildMayOverrideTheThresholds() throws {
    try withDirectory { directory in
        try makeModel(in: directory)
        try write(manifest(), ImageModel.manifestName, in: directory)

        guard
            case .ready(let settings) = resolve(
                directory, environment: override, allowOverride: true)
        else {
            Issue.record("not ready")
            return
        }
        #expect(settings.explicitThreshold == 0 && settings.sexyThreshold == 0)
    }
}

@Test(
    "a manifest that cannot be honoured leaves image scanning off",
    arguments: [
        "not json", manifest(geometry: "tile-max-224"), manifest(explicit: 1.5),
        manifest(sexy: -0.1), manifest(computeUnit: "tpu"), manifest(revision: ""),
    ])
func badManifest(text: String) throws {
    try withDirectory { directory in
        try makeModel(in: directory)
        try write(text, ImageModel.manifestName, in: directory)

        guard case .off(let reason) = resolve(directory) else {
            Issue.record("must be off")
            return
        }
        #expect(reason.contains("manifest"), "\(reason)")
    }
}

@Test func aMissingManifestOrModelSaysWhich() throws {
    try withDirectory { directory in
        #expect(resolve(directory) == .off("no \(ImageModel.compiledName) in bundle"))
        try makeModel(in: directory)
        #expect(resolve(directory) == .off("no \(ImageModel.manifestName) in bundle"))
    }
}

// MARK: - Staging for the bundle

private func stage(
    in directory: URL, artifactRevision: String = revision, input: String? = "image"
) throws {
    try makeModel(in: directory)
    try write(manifest(), ImageModel.manifestName, in: directory)
    let kind = input.map { ", \"input\": \"\($0)\"" } ?? ""
    try write("{\"revision\": \"\(artifactRevision)\"\(kind)}", "model.json", in: directory)
    try write("MIT", "LICENSE-Freepik.txt", in: directory)
    try write("MIT", "LICENSE-EVA.txt", in: directory)
}

@Test func theBundleTakesTheModelItsManifestAndBothNotices() throws {
    try withDirectory { directory in
        try stage(in: directory)

        let names = try ImageModel.bundleResources(from: directory).map(\.lastPathComponent)

        #expect(
            names == [
                ImageModel.compiledName, ImageModel.manifestName, "LICENSE-Freepik.txt",
                "LICENSE-EVA.txt",
            ])
    }
}

@Test func aModelOfAnotherRevisionThanTheManifestIsRefused() throws {
    try withDirectory { directory in
        try stage(in: directory, artifactRevision: String(repeating: "0", count: 40))

        #expect(throws: ImageModel.StagingError.self) {
            _ = try ImageModel.bundleResources(from: directory)
        }
    }
}

@Test(
    "a model that does not take an image is refused",
    arguments: [nil, "tensor"] as [String?])
func aModelWithAnotherInputIsRefused(input: String?) throws {
    try withDirectory { directory in
        try stage(in: directory, input: input)

        #expect(throws: ImageModel.StagingError.inputMismatch(model: input)) {
            _ = try ImageModel.bundleResources(from: directory)
        }
    }
}

@Test func aStagingDirectoryWithoutItsNoticesIsRefused() throws {
    try withDirectory { directory in
        try stage(in: directory)
        try FileManager.default.removeItem(
            at: directory.appendingPathComponent("LICENSE-EVA.txt"))

        #expect(throws: ImageModel.StagingError.self) {
            _ = try ImageModel.bundleResources(from: directory)
        }
    }
}

@Test func theCommittedManifestIsOneTheDaemonAccepts() throws {
    let committed = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent(ImageModel.manifestName)
    try withDirectory { directory in
        try makeModel(in: directory)
        try FileManager.default.copyItem(
            at: committed, to: directory.appendingPathComponent(ImageModel.manifestName))

        guard case .ready(let settings) = resolve(directory) else {
            Issue.record("committed manifest rejected")
            return
        }
        #expect(settings.computeUnit == .neuralEngine)
        #expect(settings.sexyThreshold == 0.5 && settings.explicitThreshold == 0.5)
    }
}
