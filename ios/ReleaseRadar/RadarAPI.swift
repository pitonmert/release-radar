import Foundation
import DeviceCheck
import CryptoKit

struct Feed: Decodable {
    let sources: [String]
    let items: [Release]
}

struct Release: Decodable, Identifiable {
    let id: String
    let title: String
    let source: String
    let date: String?
    let url: URL?
    let summary: Summary?
}

struct Summary: Decodable {
    let overview: String
    let critical, features, fixes, changes, code_examples: [String]
}

struct Preferences: Encodable {
    let token: String?
    let sources: [String]
}

enum RadarError: Error {
    case unavailable, rejected, configuration
}

actor RadarAPI {
    private struct Challenge: Decodable { let nonce: String }
    private struct Proof: Encodable {
        let nonce, key, proof, body: String
    }

    private let attest = DCAppAttestService.shared
    private let storageKey = "attestedKey"
    private var active = false

    private func request(_ action: String, proof: Proof? = nil) async throws -> Data {
        guard let address = Bundle.main.object(forInfoDictionaryKey: "RadarAPI") as? String,
              let base = URL(string: address), base.scheme == "https",
              base.host != "radar.example.com" else { throw RadarError.configuration }
        var request = URLRequest(url: base.appendingPathComponent(action))
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if let proof {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONEncoder().encode(proof)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode
        if status == 401 { throw RadarError.rejected }
        guard status == 200 else { throw RadarError.unavailable }
        return data
    }

    private func nonce() async throws -> String {
        try JSONDecoder().decode(Challenge.self, from: await request("challenge")).nonce
    }

    private func key() async throws -> String {
        if let stored = UserDefaults.standard.string(forKey: storageKey) { return stored }
        guard attest.isSupported else { throw RadarError.unavailable }
        let id = try await attest.generateKey()
        let challenge = try await nonce()
        let hash = Data(SHA256.hash(data: Data(challenge.utf8)))
        let result = try await attest.attestKey(id, clientDataHash: hash)
        _ = try await request("register", proof: Proof(
            nonce: challenge, key: id, proof: result.base64EncodedString(), body: ""
        ))
        UserDefaults.standard.set(id, forKey: storageKey)
        return id
    }

    func send(_ action: String, body: String = "") async throws -> Data {
        while active { try await Task.sleep(for: .milliseconds(50)) }
        active = true
        defer { active = false }
        let id = try await key()
        let challenge = try await nonce()
        let payload = Data("\(challenge)\n\(action)\n\(body)".utf8)
        do {
            let assertion = try await attest.generateAssertion(id, clientDataHash: Data(SHA256.hash(data: payload)))
            return try await request(action, proof: Proof(
                nonce: challenge, key: id, proof: assertion.base64EncodedString(), body: body
            ))
        } catch RadarError.rejected {
            UserDefaults.standard.removeObject(forKey: storageKey)
            throw RadarError.rejected
        } catch let error as DCError where error.code == .invalidKey {
            UserDefaults.standard.removeObject(forKey: storageKey)
            throw error
        }
    }
}
