import Foundation

protocol CLIClientProtocol {
    func run(_ args: [String], completion: @escaping (Data?, String?) -> Void)
}

final class PythonCLIClient: CLIClientProtocol {
    private let scriptPath: String

    init(scriptPath: String? = nil) {
        if let explicit = scriptPath {
            self.scriptPath = explicit
            return
        }
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser.path
        let candidates: [String] = [
            "\(home)/.agents/skills/today-left/scripts/today_left_cli.py",
            Bundle.main.resourceURL?.appendingPathComponent("cli/today_left_cli.py").path ?? "",
            "\(fm.currentDirectoryPath)/cli/today_left_cli.py",
        ]
        self.scriptPath = candidates.first(where: { !$0.isEmpty && fm.fileExists(atPath: $0) }) ?? candidates[0]
    }

    func run(_ args: [String], completion: @escaping (Data?, String?) -> Void) {
        let path = scriptPath
        DispatchQueue.global(qos: .userInitiated).async {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            proc.arguments = ["python3", path] + args
            let outPipe = Pipe()
            let errPipe = Pipe()
            proc.standardOutput = outPipe
            proc.standardError = errPipe
            do {
                try proc.run()
                let data = outPipe.fileHandleForReading.readDataToEndOfFile()
                let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
                proc.waitUntilExit()
                if proc.terminationStatus == 0 {
                    completion(data, nil)
                } else {
                    let errStr = String(data: errData, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
                    completion(nil, errStr)
                }
            } catch {
                completion(nil, error.localizedDescription)
            }
        }
    }
}
