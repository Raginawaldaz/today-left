import Foundation

struct MainAppBridge: Codable {
    let port: Int
    let token: String
}

final class MainAppClient: CLIClientProtocol {
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    func run(_ args: [String], completion: @escaping (Data?, String?) -> Void) {
        guard let request = makeRequest(args) else {
            completion(nil, "请在主窗口完成这项操作")
            return
        }
        session.dataTask(with: request) { data, response, error in
            if error != nil {
                completion(nil, "主程序未运行")
                return
            }
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if status == 401 {
                completion(nil, Self.detail(from: data) ?? "请先登录")
                return
            }
            if status < 200 || status >= 300 {
                completion(nil, Self.detail(from: data) ?? "主程序请求失败")
                return
            }
            completion(data, nil)
        }.resume()
    }

    private func makeRequest(_ args: [String]) -> URLRequest? {
        guard let bridge = loadBridge() else { return nil }
        guard let mapped = map(args) else { return nil }
        guard let url = URL(string: "http://127.0.0.1:\(bridge.port)\(mapped.path)") else { return nil }
        var request = URLRequest(url: url, timeoutInterval: 8)
        request.httpMethod = mapped.method
        request.setValue("1", forHTTPHeaderField: "X-Today-Left")
        request.setValue(bridge.token, forHTTPHeaderField: "X-Today-Left-Pet")
        if let body = mapped.body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        return request
    }

    private func loadBridge() -> MainAppBridge? {
        let url = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".today-left/bridge.json")
        guard let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(MainAppBridge.self, from: data)
    }

    private func map(_ args: [String]) -> (method: String, path: String, body: Data?)? {
        guard let command = args.first else { return nil }
        if command == "board" {
            return ("GET", "/api/pet/board", nil)
        }
        if command == "done" || command == "reopen" {
            guard args.count >= 2, let taskId = Int(args[1]) else { return nil }
            let payload: [String: Any] = ["id": taskId, "done": command == "done"]
            return ("POST", "/api/pet/done", try? JSONSerialization.data(withJSONObject: payload))
        }
        if command == "add" {
            return mapAdd(args)
        }
        return nil
    }

    private func mapAdd(_ args: [String]) -> (method: String, path: String, body: Data?)? {
        var title = ""
        var due: String?
        var index = 1
        while index < args.count {
            let token = args[index]
            if token == "--title", index + 1 < args.count {
                title = args[index + 1]
                index += 2
                continue
            }
            if token == "--due", index + 1 < args.count {
                due = args[index + 1]
                index += 2
                continue
            }
            index += 1
        }
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return nil }
        var payload: [String: Any] = ["title": trimmed]
        if let due, !due.isEmpty { payload["due_date"] = due }
        return ("POST", "/api/pet/add", try? JSONSerialization.data(withJSONObject: payload))
    }

    private static func detail(from data: Data?) -> String? {
        guard let data,
              let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let detail = payload["detail"] as? String,
              !detail.isEmpty else { return nil }
        return detail
    }
}

final class SwitchableCLIClient: CLIClientProtocol {
    private let standalone: CLIClientProtocol
    private let mainApp: CLIClientProtocol
    var useMainApp: Bool

    init(
        standalone: CLIClientProtocol = PythonCLIClient(),
        mainApp: CLIClientProtocol = MainAppClient(),
        useMainApp: Bool = UserDefaults.standard.object(forKey: "pet_use_main_app") as? Bool ?? true
    ) {
        self.standalone = standalone
        self.mainApp = mainApp
        self.useMainApp = useMainApp
    }

    func run(_ args: [String], completion: @escaping (Data?, String?) -> Void) {
        if useMainApp {
            mainApp.run(args, completion: completion)
            return
        }
        standalone.run(args, completion: completion)
    }
}
