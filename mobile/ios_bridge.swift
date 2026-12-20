import AppIntents
import Foundation

struct SendVektoCommand: AppIntent {
    static var title: LocalizedStringResource = "Run Vekto Command"

    @Parameter(title: "Command")
    var commandText: String

    @Parameter(title: "Server URL")
    var serverURL: String

    @Parameter(title: "Vekto Session Token")
    var sessionToken: String

    func perform() async throws -> some IntentResult & ReturnsValue<String> {
        guard let url = URL(string: "\(serverURL)/command") else {
            return .result(value: "Invalid server URL")
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue(sessionToken, forHTTPHeaderField: "X-Vekto-Token")
        request.httpBody = try JSONEncoder().encode(["text": commandText, "device": "ios"])

        let (data, _) = try await URLSession.shared.data(for: request)
        let responseText = String(data: data, encoding: .utf8) ?? "Done"
        return .result(value: responseText)
    }
}
