import Foundation
import AVFoundation
let out = URL(fileURLWithPath: CommandLine.arguments[1])
let text = "He's all here. Every step of him. Almost every minute. Photos, some video. A complete report. So...everything as we agreed."
let synth = AVSpeechSynthesizer()
let utterance = AVSpeechUtterance(string: text)
let voices = AVSpeechSynthesisVoice.speechVoices()
let voice = voices.first { $0.name == "Daniel" } ?? AVSpeechSynthesisVoice(language: "en-US")!
utterance.voice = voice
utterance.rate = 0.43
utterance.pitchMultiplier = 0.9
var audioFile: AVAudioFile?
var events: [[String: Any]] = []
var chunks: [[String: Any]] = []
var total: Int64 = 0
var sampleRate: Double = 0
var bytesPerFrame: UInt32 = 0
var done = false
synth.write(utterance, toBufferCallback: { buffer in
    guard let pcm = buffer as? AVAudioPCMBuffer else { return }
    if pcm.frameLength == 0 { done = true; return }
    do {
        if audioFile == nil {
            sampleRate = pcm.format.sampleRate
            bytesPerFrame = pcm.format.streamDescription.pointee.mBytesPerFrame
            audioFile = try AVAudioFile(forWriting: out, settings: pcm.format.settings)
        }
        chunks.append(["start_frame": total, "frames": pcm.frameLength])
        try audioFile!.write(from: pcm)
        total += Int64(pcm.frameLength)
    } catch { print("ERROR \(error)"); done = true }
}, toMarkerCallback: { markers in
    for marker in markers {
        let range = marker.textRange
        let word = range.location != NSNotFound && range.location + range.length <= (text as NSString).length ? (text as NSString).substring(with: range) : ""
        events.append(["kind":marker.mark.rawValue,"offset":marker.byteSampleOffset,"buffered_frames":total,"phoneme":marker.phoneme,"word":word,"location":range.location,"length":range.length])
    }
})
let deadline = Date().addingTimeInterval(90)
while !done && Date() < deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.05)) }
audioFile = nil
let report: [String: Any] = ["text":text,"voice":voice.name,"sample_rate":sampleRate,"bytes_per_frame":bytesPerFrame,"frames":total,"events":events,"chunks":chunks]
let data = try JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys])
try data.write(to: out.deletingPathExtension().appendingPathExtension("json"))
print("SYNTHESIZED \(voice.name), \(Double(total)/max(1,sampleRate)) seconds, \(events.count) markers")
