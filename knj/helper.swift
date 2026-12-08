// What macOS offers and Python cannot call: on-device translation, the system dictionaries, a lemmatizer.
// One JSON request per line on stdin, one JSON reply per line on stdout. Built and started by knj/lookup.py.

import CoreServices
import Foundation
import NaturalLanguage
import Translation

struct Failure: Error {
    let message: String
}

typealias CopySet = @convention(c) () -> Unmanaged<CFSet>?
typealias GetArray = @convention(c) (DCSDictionary?) -> Unmanaged<CFArray>?
typealias GetString = @convention(c) (DCSDictionary) -> Unmanaged<CFString>?
typealias CopyRecords = @convention(c) (DCSDictionary, CFString, Int, Int) -> Unmanaged<CFArray>?
typealias CopyData = @convention(c) (CFTypeRef, Int) -> Unmanaged<CFString>?

// DictionaryServices only exports "search the dictionaries enabled in Dictionary.app"; picking one, and seeing
// every entry a word has in it, needs the functions it keeps private. They are looked up by name, and without
// them there are just no dictionaries.
func function<T>(_ name: String, _ type: T.Type) -> T? {
    dlsym(UnsafeMutableRawPointer(bitPattern: -2), name).map { unsafeBitCast($0, to: type) }
}

struct Dictionary {
    let ref: DCSDictionary
    let name: String
    let languages: Set<String>
}

final class Dictionaries {
    var all: [Dictionary] = []
    let records = function("DCSCopyRecordsForSearchString", CopyRecords.self)
    let data = function("DCSRecordCopyData", CopyData.self)

    init() {
        guard let copy = function("DCSCopyAvailableDictionaries", CopySet.self),
            let name = function("DCSDictionaryGetName", GetString.self),
            let languages = function("DCSDictionaryGetLanguages", GetArray.self),
            let found = copy()?.takeRetainedValue() as NSSet?
        else { return }
        let active = function("DCSGetActiveDictionaries", GetArray.self)?(nil)?.takeUnretainedValue() as [AnyObject]? ?? []
        all = found.allObjects.map { item in
            let ref = item as! DCSDictionary
            let pairs = languages(ref)?.takeUnretainedValue() as? [[String: String]] ?? []
            // "en_US" and "en" are the same language here
            let codes = pairs.compactMap { $0["DCSDictionaryIndexLanguage"]?.split { $0 == "_" || $0 == "-" }.first }
            return Dictionary(
                ref: ref, name: name(ref)?.takeUnretainedValue() as String? ?? "", languages: Set(codes.map(String.init)))
        }
        // the user's own order first, then a stable one
        func rank(_ d: Dictionary) -> Int { active.firstIndex { $0 === d.ref } ?? active.count }
        all.sort { (rank($0), $0.name) < (rank($1), $1.name) }
    }

    // What the first dictionary of these languages that has the word says: one listed but not downloaded has
    // nothing. A word can have several entries (avions: avion, avoir), so up to three are given.
    func entry(_ word: String, _ lang: String, _ target: String?) -> [String: String]? {
        guard let records, let data else { return nil }
        let languages = Set([lang, target].compactMap { $0 })
        for dictionary in all where dictionary.languages == languages {
            var found = records(dictionary.ref, word as CFString, 0, 8)?.takeRetainedValue() as [AnyObject]? ?? []
            // a bilingual dictionary has both directions in one, and "pour" is a word in both: Oxford's entries
            // name theirs ("b-fr-en"), which is the only way to tell them apart
            if let target {
                found = found.filter {
                    let markup = data($0, 0)?.takeRetainedValue() as String? ?? ""
                    return markup.contains("-\(lang)-\(target)") || !markup.contains("-\(target)-\(lang)")
                }
            }
            let texts = found.prefix(3).compactMap { data($0, 3)?.takeRetainedValue() as String? }
            if !texts.isEmpty {
                let text = texts.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.joined(separator: "\n\n")
                return ["dictionary": dictionary.name, "text": text]
            }
        }
        return nil
    }
}

func lemma(_ word: String, _ lang: String) -> String? {
    let tagger = NLTagger(tagSchemes: [.lemma])
    tagger.string = word
    tagger.setLanguage(NLLanguage(lang), range: word.startIndex..<word.endIndex)
    return tagger.tag(at: word.startIndex, unit: .word, scheme: .lemma).0?.rawValue
}

final class Helper {
    let dictionaries = Dictionaries()
    var sessions: [String: TranslationSession] = [:]

    func define(_ word: String, _ lang: String, _ target: String) -> [String: Any] {
        // the dictionaries find most inflected forms themselves; the lemmatizer is wrong too often to go first
        for form in [word, lemma(word, lang)].compactMap({ $0 }) {
            let translation = dictionaries.entry(form, lang, target)
            let definition = dictionaries.entry(form, lang, nil)
            if translation != nil || definition != nil {
                return ["translation": translation as Any? ?? NSNull(), "definition": definition as Any? ?? NSNull()]
            }
        }
        return ["translation": NSNull(), "definition": NSNull()]
    }

    func session(_ source: String, _ target: String) async throws -> TranslationSession {
        if let made = sessions[source + ">" + target] { return made }
        let availability = LanguageAvailability()
        let supported = await availability.supportedLanguages
        // "en" stands for whichever English is downloaded
        func variants(_ identifier: String) -> [Locale.Language] {
            let asked = Locale.Language(identifier: identifier)
            return [asked] + supported.filter { $0.languageCode == asked.languageCode && $0 != asked }
        }
        for from in variants(source) {
            for to in variants(target) where await availability.status(from: from, to: to) == .installed {
                let made = TranslationSession(installedSource: from, target: to)
                sessions[source + ">" + target] = made
                return made
            }
        }
        throw Failure(
            message: "Translation from \(source) to \(target) is not downloaded. "
                + "Get both in System Settings > General > Language & Region > Translation Languages.")
    }

    func translate(_ texts: [String], _ source: String, _ target: String) async throws -> [String] {
        let session = try await session(source, target)
        let requests = texts.enumerated().map {
            TranslationSession.Request(sourceText: $1, clientIdentifier: String($0))
        }
        var out = Array(repeating: "", count: texts.count)
        for try await response in session.translate(batch: requests) {
            out[Int(response.clientIdentifier!)!] = response.targetText
        }
        return out
    }

    func handle(_ request: [String: Any]) async throws -> [String: Any] {
        let lang = request["lang"] as? String ?? ""
        let target = request["target"] as? String ?? ""
        switch request["op"] as? String {
        case "translate":
            return ["texts": try await translate(request["texts"] as? [String] ?? [], lang, target)]
        case "define":
            return define(request["word"] as? String ?? "", lang, target)
        default:
            throw Failure(message: "unknown request")
        }
    }
}

@main
struct Main {
    static func main() async {
        let helper = Helper()
        while let line = readLine() {
            var reply: [String: Any]
            do {
                let request = try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any]
                reply = try await helper.handle(request ?? [:])
            } catch let failure as Failure {
                reply = ["error": failure.message]
            } catch {
                reply = ["error": error.localizedDescription]
            }
            FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: reply) + Data("\n".utf8))
        }
    }
}
