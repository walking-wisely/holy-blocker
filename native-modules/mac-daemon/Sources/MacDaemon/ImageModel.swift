import Foundation
import ImageSandboxFFI

/// The classifier model as the bundle seals it: the compiled model and the manifest that ties the
/// thresholds to it. See docs/decisions/freepik-image-model.md.
public enum ImageModel {
    public static let compiledName = "image-model.mlmodelc"
    public static let manifestName = "image-model.json"
    public static let noticeNames = ["LICENSE-Freepik.txt", "LICENSE-EVA.txt"]
    /// Written beside the model by `machine-learning/bench/export.py`.
    static let provenanceName = "model.json"
    /// The kind of input the linked classifier feeds the model.
    static let modelInput = "image"

    struct Manifest: Decodable {
        let model: String
        let revision: String
        let geometry: String
        let sexyThreshold: Float
        let explicitThreshold: Float
        let computeUnit: String

        enum CodingKeys: String, CodingKey {
            case model, revision, geometry
            case sexyThreshold = "sexy_threshold"
            case explicitThreshold = "explicit_threshold"
            case computeUnit = "compute_unit"
        }
    }

    public struct Settings: Equatable, Sendable {
        public let model: URL
        public let sexyThreshold: Float
        public let explicitThreshold: Float
        public let computeUnit: ModelComputeUnit

        public init(
            model: URL, sexyThreshold: Float, explicitThreshold: Float,
            computeUnit: ModelComputeUnit
        ) {
            self.model = model
            self.sexyThreshold = sexyThreshold
            self.explicitThreshold = explicitThreshold
            self.computeUnit = computeUnit
        }
    }

    public enum Resolution: Equatable, Sendable {
        case ready(Settings)
        /// Why image scanning is off.
        case off(String)
    }

    private static let computeUnits: [String: ModelComputeUnit] = [
        "neural-engine": .neuralEngine, "gpu": .gpu, "cpu": .cpuOnly, "all": .all,
    ]

    /// `inputSize` is the model input the linked classifier was built for. `allowOverride` lets
    /// the environment replace the sealed thresholds, which only a development build passes.
    public static func resolve(
        resources: URL?, inputSize: UInt32, environment: [String: String], allowOverride: Bool,
        fileManager: FileManager = .default
    ) -> Resolution {
        let model = resources?.appendingPathComponent(compiledName)
        guard let resources, let model, fileManager.fileExists(atPath: model.path) else {
            return .off("no \(compiledName) in bundle")
        }
        let file = resources.appendingPathComponent(manifestName)
        guard let data = fileManager.contents(atPath: file.path) else {
            return .off("no \(manifestName) in bundle")
        }
        let manifest: Manifest
        do {
            manifest = try JSONDecoder().decode(Manifest.self, from: data)
        } catch {
            return .off("manifest is unreadable: \(error.localizedDescription)")
        }
        guard !manifest.revision.isEmpty else { return .off("manifest names no revision") }
        guard manifest.geometry == "tile-max-\(inputSize)" else {
            return .off("manifest is for geometry \(manifest.geometry), this build is \(inputSize)")
        }
        guard let unit = computeUnits[manifest.computeUnit] else {
            return .off("manifest names an unknown compute unit \(manifest.computeUnit)")
        }
        var sexy = manifest.sexyThreshold
        var explicit = manifest.explicitThreshold
        if allowOverride {
            sexy = environment["HOLY_BLOCKER_IMAGE_SEXY_THRESHOLD"].flatMap(Float.init) ?? sexy
            explicit = environment["HOLY_BLOCKER_IMAGE_THRESHOLD"].flatMap(Float.init) ?? explicit
        }
        guard (0...1).contains(sexy), (0...1).contains(explicit) else {
            return .off("manifest or override threshold is outside 0...1")
        }
        return .ready(
            Settings(
                model: model, sexyThreshold: sexy, explicitThreshold: explicit, computeUnit: unit))
    }

    public enum StagingError: Error, Equatable, CustomStringConvertible {
        case missing(String)
        case revisionMismatch(manifest: String, model: String)
        case inputMismatch(model: String?)

        public var description: String {
            switch self {
            case .missing(let name): return "no readable \(name)"
            case .revisionMismatch(let manifest, let model):
                return "the manifest names revision \(manifest), the model was built from \(model)"
            case .inputMismatch(let model):
                return "the model takes \(model ?? "an unrecorded") input, this build needs "
                    + "\(ImageModel.modelInput); export it again with "
                    + "machine-learning/bench/export.py"
            }
        }
    }

    /// What `bundle` seals into `Resources`, from a directory holding the compiled model, the
    /// manifest, the export's provenance file and the notices.
    public static func bundleResources(
        from directory: URL, fileManager: FileManager = .default
    ) throws -> [URL] {
        let names = [compiledName, manifestName] + noticeNames
        for name in names + [provenanceName]
        where !fileManager.fileExists(atPath: directory.appendingPathComponent(name).path) {
            throw StagingError.missing(name)
        }

        struct Provenance: Decodable {
            let revision: String
            let input: String?
        }
        func read<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
            guard
                let data = fileManager.contents(
                    atPath: directory.appendingPathComponent(name).path),
                let value = try? JSONDecoder().decode(type, from: data)
            else { throw StagingError.missing(name) }
            return value
        }
        let manifest = try read(Manifest.self, manifestName)
        let provenance = try read(Provenance.self, provenanceName)
        guard manifest.revision == provenance.revision else {
            throw StagingError.revisionMismatch(
                manifest: manifest.revision, model: provenance.revision)
        }
        guard provenance.input == modelInput else {
            throw StagingError.inputMismatch(model: provenance.input)
        }
        return names.map { directory.appendingPathComponent($0) }
    }
}
