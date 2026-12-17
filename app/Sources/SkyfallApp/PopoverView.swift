import SkyfallClient
import SkyfallCore
import SwiftUI

/// Floating command bar shared by the shortcut, menu and screenshot renderer.
struct PopoverView: View {
    @ObservedObject var state: AppState
    var openSettings: () -> Void = {}
    var openHistory: () -> Void = {}
    /// The tallest the box may be on the screen it opens on
    /// (`CommandBox.maxHeight`); nil for previews and `--shot` renders.
    var maximumHeight: CGFloat?
    @ViewState private var activityHeight: CGFloat = 0
    @FocusState var askFocused: Bool

    var dismissBar: () -> Void = {}
    var barWidth: CGFloat = 510
    @ViewState private var expanded = false
    @ViewState private var compact = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var active: Bool { state.current != nil || state.live }
    private var canAsk: Bool { !state.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    private func submit() {
        guard canAsk, !state.listening else { return }
        let request = state.draft
        expanded = false
        compact = true
        askFocused = false
        NSApp.deactivate()
        state.ask(request)
    }

    private func voice() {
        if state.live { state.setLive(false) }
        else if state.listening { state.stopListening() }
        else { state.startListening() }
    }

    private func stop() {
        if state.live { state.setLive(false) }
        state.stop()
        compact = false
    }

    var body: some View {
        VStack(spacing: 6) {
            if state.listening || (compact && active) {
                VStack(spacing: -2) {
                    badge
                    HStack(spacing: 7) {
                        Button {
                            if state.listening { voice() } else { compact = false; askFocused = true }
                        } label: {
                            Text(state.listening ? "Listening" : state.current?.steps.last?.text ?? statusText.0)
                                .font(.system(size: 13, weight: .medium)).lineLimit(1)
                        }.buttonStyle(.plain)
                        Button {
                            if state.listening { voice() } else { stop() }
                        } label: {
                            Image(systemName: "stop.fill").font(.system(size: 9))
                                .frame(width: 21, height: 21).foregroundStyle(Color(nsColor: .windowBackgroundColor))
                                .background(Color.primary, in: Circle())
                        }
                        .buttonStyle(.plain).accessibilityLabel(state.listening ? "Finish speaking" : "Stop task")
                    }
                    .padding(.leading, 13).padding(.trailing, 6).frame(height: 32)
                    .background(glass)
                }.frame(maxWidth: min(300, barWidth)).fixedSize(horizontal: true, vertical: false)
            } else {
                HStack(spacing: 8) {
                    badge
                    TextField("Ask Skyfall anything", text: $state.draft)
                        .textFieldStyle(.plain).font(.system(size: 16))
                        .focused($askFocused).onSubmit { submit() }
                        .accessibilityLabel("Task")
                    Button { expanded.toggle() } label: {
                        HStack(spacing: 5) {
                            Text(state.mode == .dryRun ? "Preview" : state.mode.title)
                                .font(.system(size: 12, weight: .medium))
                            Image(systemName: expanded ? "chevron.up" : "chevron.down").font(.system(size: 9))
                        }
                        .padding(.horizontal, 10).frame(height: 30)
                        .background(.primary.opacity(0.055), in: Capsule())
                    }
                    .buttonStyle(.plain).help("Mode, model and history")
                    mic
                    if active && !canAsk { stopButton }
                    else {
                        Button(action: submit) {
                            Image(systemName: "arrow.up").font(.system(size: 16, weight: .semibold))
                                .frame(width: 34, height: 34).foregroundStyle(Color(nsColor: .windowBackgroundColor))
                                .background(Color.primary, in: Circle())
                        }
                        .buttonStyle(.plain).accessibilityLabel("Send task").disabled(!canAsk)
                    }
                    Button(action: dismissBar) {
                        Image(systemName: "xmark").font(.system(size: 12, weight: .medium))
                            .foregroundStyle(.secondary).frame(width: 24, height: 30)
                    }.buttonStyle(.plain).help("Hide Skyfall").accessibilityLabel("Hide Skyfall")
                }
                .padding(.horizontal, 10).frame(width: barWidth, height: 58)
                .background(glass)
                .onAppear { askFocused = true }
                if active || state.status == .connected || state.brainNote != nil {
                    HStack(spacing: 7) {
                        Circle().fill(statusText.1).frame(width: 7, height: 7)
                        Text(state.status == .connected ? state.sendingText : state.brainNote ?? statusText.0)
                            .lineLimit(2).font(.system(size: 12, weight: .medium))
                        if active {
                            Button("Stop", action: stop).buttonStyle(.plain).foregroundStyle(P.cutaway)
                        } else if state.status != .connected {
                            Button("Retry") { state.connect() }.buttonStyle(LinkButton())
                        }
                    }
                    .padding(.horizontal, 13).padding(.vertical, 6).background(glass)
                    .frame(maxWidth: barWidth)
                }
                if expanded || state.answer != nil || state.current != nil {
                    ScrollView {
                        VStack(spacing: 12) {
                            if expanded {
                                header
                                if let offer = state.modelOffer { modelOffer(offer) }
                                mode
                                talkHint
                                if let note = state.talkMovedNote ?? state.shortcutNote {
                                    shortcutNotice(note, dismissable: state.talkMovedNote != nil)
                                }
                                if let note = state.updateNote { updateNotice(note) }
                            }
                            if let a = state.answer { answerCard(a) }
                            if let t = state.current { now(t) }
                            if expanded { recent; footer }
                        }
                        .padding(16)
                        .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { activityHeight = $0 }
                    }
                    .scrollBounceBehavior(.basedOnSize)
                    .frame(width: barWidth, height: min(activityHeight > 0 ? activityHeight : 180,
                                                       max(80, (maximumHeight ?? 650) - 116)))
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 22))
                }
            }
        }
        .foregroundStyle(.primary)
        .fixedSize(horizontal: false, vertical: true)
        .onChange(of: state.listening) { _, listening in if listening { compact = true } }
        .onChange(of: active) { _, running in if !running { compact = false } }
        .onExitCommand { if expanded { expanded = false } else if !state.listening { dismissBar() } }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: expanded)
    }

    private var glass: some View {
        Capsule().fill(.regularMaterial)
            .overlay(Capsule().strokeBorder(.white.opacity(0.46), lineWidth: 1))
    }

    private var badge: some View {
        Button {
            if state.listening { voice() }
            else if compact { compact = false }
            else { expanded.toggle() }
        } label: {
            SkyfallOrb().frame(width: state.listening || (compact && active) ? 52 : 38,
                                height: state.listening || (compact && active) ? 52 : 38)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(state.listening ? "Finish speaking" : "Skyfall controls")
    }

    private var mic: some View {
        Button(action: voice) {
            Image(systemName: state.listening || state.live ? "waveform" : "mic")
                .font(.system(size: 18, weight: .medium)).frame(width: 32, height: 34)
                .foregroundStyle(state.listening || state.live ? P.canopy : P.ink)
        }
        .buttonStyle(.plain).keyboardShortcut("d", modifiers: .command)
        .accessibilityLabel(state.listening || state.live ? "Stop listening" : "Talk")
        .help("Switch voice and typing (⌘D)")
    }

    private var stopButton: some View {
        Button(action: stop) {
            Image(systemName: "stop.fill").frame(width: 32, height: 32)
                .foregroundStyle(.white).background(P.cutaway, in: Circle())
        }
        .buttonStyle(.plain).accessibilityLabel("Stop task")
    }

    var statusText: (String, Color) {
        switch state.status {
        case .off: return ("Not connected", P.ink3)
        case .connecting: return ("Connecting", P.hold)
        case .unreachable: return ("Not reachable", P.cutaway)
        case .connected:
            let s = state.menuBarActivity.displayLabel
            return s == .idle ? ("Ready", P.landed) : (s.word, s.dot)
        }
    }

    /// The selected model cannot do real work (the Demo model, or no key):
    /// say so plainly and offer one click to a model that can.
    func modelOffer(_ offer: ModelChoice.Offer) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(P.hold)
                Text(offer.note).font(T.callout).foregroundStyle(P.ink).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)
            HStack(spacing: 10) {
                Button(offer.title) { if !state.acceptModelOffer() { openSettings() } }.buttonStyle(PrimaryButton())
                if offer.provider != nil {
                    Button("Other models") { openSettings() }.buttonStyle(LinkButton())
                }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card).stroke(P.hold.opacity(0.6), lineWidth: 1))
        .onAppear { if state.chatgptSignIn == .unchecked { state.checkChatGPTPlan() } }
    }

    var header: some View {
        HStack(spacing: 8) {
            DropMark(size: 24)
            Text("Skyfall").font(T.title).foregroundStyle(P.ink)
            Spacer()
            HStack(spacing: 5) {
                Circle().fill(statusText.1).frame(width: 6, height: 6)
                Text(statusText.0).font(T.caption).foregroundStyle(P.ink2)
            }
            .accessibilityElement(children: .combine)
            Button(action: openSettings) {
                Image(systemName: "gearshape").font(.system(size: 13)).foregroundStyle(P.ink2).frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Settings")
        }
    }

    /// The talk shortcut, in words, right under the field (users asked for a
    /// shortcut that already existed), plus the instant commands.
    var talkHint: some View {
        HStack(spacing: 6) {
            Text("Hold").font(T.caption).foregroundStyle(P.ink2)
            Keycap(text: state.companion.talk.display)
            Text("to talk from any app").font(T.caption).foregroundStyle(P.ink2)
            Spacer(minLength: 4)
            Text("Instant: \u{201C}scroll down\u{201D}").font(T.caption).foregroundStyle(P.ink3).lineLimit(1)
                .help("Instant commands need no model: " + Skyfall.instantExamples.joined(separator: ", "))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Talk shortcut: hold \(state.companion.talk.words), from any app")
    }

    /// Under the talk hint: the shortcut was changed for this Mac, or the
    /// chosen one is held by macOS or another app (also in Settings > Shortcuts).
    func shortcutNotice(_ note: String, dismissable: Bool) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "keyboard").font(.system(size: 10)).foregroundStyle(P.hold)
            Text(note).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if dismissable {
                Button("OK") { state.talkMovedNote = nil }.buttonStyle(LinkButton())
            } else {
                Button("Change") { openSettings() }.buttonStyle(LinkButton())
            }
        }
    }

    /// The opt-in daily check found a newer release: it only tells, the user downloads.
    func updateNotice(_ note: String) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "arrow.down.circle").font(.system(size: 10)).foregroundStyle(P.sky)
            Text(note).font(T.caption).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Download…") { state.openUpdate() }.buttonStyle(LinkButton())
            Button("Later") { state.updateNote = nil }.buttonStyle(LinkButton())
        }
        .accessibilityElement(children: .contain)
    }

    /// Live: always-on voice + screen session (README: Live mode).
    var liveToggle: some View {
        HStack(spacing: 8) {
            Circle().fill(state.live ? P.canopy : P.ink3).frame(width: 6, height: 6)
            VStack(alignment: .leading, spacing: 1) {
                Text("Live").font(T.label).foregroundStyle(P.ink)
                Text(state.live ? (state.liveDetail ?? "Listening and watching") : "Talk while it watches and acts")
                    .font(T.caption).foregroundStyle(P.ink2).lineLimit(1)
            }
            Spacer()
            Toggle("", isOn: Binding(get: { state.live }, set: { state.setLive($0) }))
                .toggleStyle(.switch).controlSize(.small).labelsHidden()
                .accessibilityLabel("Live mode")
        }
    }

    var mode: some View {
        VStack(alignment: .leading, spacing: 7) {
            liveToggle.padding(.bottom, 3)
            ModeSegments(mode: $state.mode, driveAllowed: state.driveConsent).disabled(active)
            Text(BrainLaunch.provider(named: state.provider).scripted && state.mode != .guide
                 ? "The Demo model always runs as a dry run (or Guide): it plans and clicks nothing."
                 : state.mode.note).font(T.callout).foregroundStyle(P.ink2)
                .animation(Theme.Motion.snappy, value: state.mode)
        }
    }

    /// The latest answer in words: copy it, or type it into the field you were in.
    func answerCard(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader(text: state.answerIsProblem ? "What happened" : "Answer",
                          trailing: AnyView(Button("Dismiss") { state.answer = nil }.buttonStyle(LinkButton())))
            Text(text).font(T.body).foregroundStyle(P.ink).lineLimit(6).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 8) {
                Button("Copy") { state.copyAnswer() }.buttonStyle(SecondaryButton())
                if !state.answerIsProblem {  // an error is for reading, never for typing into an app
                    Button("Insert") { state.insertAnswer() }.buttonStyle(SecondaryButton())
                        .help("Types the answer into the field you were in, through the safety checks, in the current mode.")
                } else {
                    Button("Copy a report") { state.copyReport() }.buttonStyle(SecondaryButton())
                        .help(DiagnosticReport.contents)
                }
                Spacer()
                if let note = state.answerNote { Text(note).font(T.caption).foregroundStyle(P.ink2) }
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
    }

    func now(_ t: TaskRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { ctx in
            VStack(alignment: .leading, spacing: 8) {
                SectionHeader(text: "Now")
                VStack(alignment: .leading, spacing: 0) {
                    HStack {
                        Text(t.title).font(T.headline).foregroundStyle(P.ink).lineLimit(1)
                        Spacer()
                        Text(elapsed(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink2)
                        Button { state.stop() } label: {
                            HStack(spacing: 4) {
                                RoundedRectangle(cornerRadius: 1.5).fill(P.cutaway).frame(width: 7, height: 7)
                                Text("Stop").font(T.label).foregroundStyle(P.ink)
                            }
                            .padding(.horizontal, 7).frame(height: 22)
                            .background(Capsule().fill(P.surface))
                            .overlay(Capsule().stroke(P.hairlineStrong, lineWidth: 0.5))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Stop task")
                    }
                    .padding(.bottom, 8)
                    ZStack(alignment: .topLeading) {
                        Rectangle().fill(P.hairlineStrong).frame(width: 1).padding(.leading, 7.5).padding(.vertical, 8)
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(t.steps) { s in
                                stepRow(s, time: ctx.date.timeIntervalSinceReferenceDate)
                                    .transition(.move(edge: .top).combined(with: .opacity))
                            }
                        }
                    }
                }
                .padding(10)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                .animation(Theme.Motion.soft, value: t.steps)
            }
        }
    }

    func stepRow(_ s: Step, time: Double) -> some View {
        HStack(spacing: 8) {
            StepGlyph(status: s.status, time: time).background(Circle().fill(P.surfaceSunken))
            Text(s.text).font(s.status == .active || s.status == .waiting ? T.headline : T.body)
                .foregroundStyle(s.status == .todo ? P.ink3 : P.ink).lineLimit(1)
            Spacer()
            if s.status == .waiting {
                Text("in \(state.countdown) s").font(T.mono).foregroundStyle(P.hold)
            } else if s.totalMs > 0 {
                Text(String(format: "%.1f s", s.totalMs / 1000)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
            }
        }
        .frame(height: 24)
        .accessibilityElement(children: .combine)
        .accessibilityValue("\(s.status.rawValue), \(String(format: "%.1f", s.totalMs / 1000)) seconds")
    }

    var recent: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader(text: "Recent", trailing: AnyView(Button("See all", action: openHistory).buttonStyle(LinkButton())))
            if state.recent.isEmpty {
                Text("Nothing yet. Ask for something above.").font(T.callout).foregroundStyle(P.ink2).frame(height: 26)
            }
            ForEach(state.recent) { t in
                HStack(spacing: 8) {
                    StepGlyph(status: t.landed ? .done : .failed)
                    Text(t.title).font(T.body).foregroundStyle(P.ink).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(formatDuration(t.duration)).font(T.mono.monospacedDigit()).foregroundStyle(P.ink3)
                    Text(ago(t.started)).font(T.caption).foregroundStyle(P.ink3).frame(width: 34, alignment: .trailing)
                }
                .frame(height: 26)
                .accessibilityElement(children: .combine)
            }
        }
    }

    var footer: some View {
        HStack(spacing: 14) {
            Button("History", action: openHistory).buttonStyle(LinkButton())
            Button("Settings", action: openSettings).buttonStyle(LinkButton())
            Spacer()
            Button("Quit") { NSApp.terminate(nil) }.buttonStyle(LinkButton())
        }
    }

    func elapsed(_ s: Double) -> String { String(format: "%d:%02d", Int(s) / 60, Int(s) % 60) }

    func ago(_ d: Date) -> String {
        let s = Date().timeIntervalSince(d)
        if s < 3600 { return "\(max(1, Int(s / 60))) m" }
        if s < 86400 { return "\(Int(s / 3600)) h" }
        let f = DateFormatter()
        f.dateFormat = "EEE"
        return f.string(from: d)
    }
}

/// Rounded, eight-lobed glass cursor drawn at the screen's backing scale.
private struct SkyfallOrb: View {
    var body: some View {
        Canvas { context, size in
            let k = min(size.width, size.height) / 64
            context.scaleBy(x: k, y: k)
            let center = CGPoint(x: 32, y: 32)
            var outline = Path()
            for index in 0...160 {
                let angle = CGFloat(index) * .pi / 80
                let radius: CGFloat = 28.9 + 1.9 * cos(8 * angle)
                let p = CGPoint(x: 32 + radius * cos(angle), y: 32 + radius * sin(angle))
                if index == 0 { outline.move(to: p) } else { outline.addLine(to: p) }
            }
            outline.closeSubpath()
            let colors = [Color(red: 0.34, green: 0.90, blue: 1), Color(red: 0.09, green: 0.61, blue: 1),
                          Color(red: 0.25, green: 0.47, blue: 0.99), Color(red: 0.78, green: 0.98, blue: 1)]
            context.fill(outline, with: .radialGradient(Gradient(colors: colors), center: center,
                                                        startRadius: 5, endRadius: 31))
            context.stroke(outline, with: .color(.white.opacity(0.68)), lineWidth: 1.4)
            var pointer = Path()
            pointer.move(to: CGPoint(x: 21, y: 25))
            pointer.addQuadCurve(to: CGPoint(x: 26, y: 20), control: CGPoint(x: 19, y: 18))
            pointer.addLine(to: CGPoint(x: 44, y: 27))
            pointer.addQuadCurve(to: CGPoint(x: 43, y: 34), control: CGPoint(x: 51, y: 31))
            pointer.addQuadCurve(to: CGPoint(x: 34, y: 43), control: CGPoint(x: 35, y: 34))
            pointer.addQuadCurve(to: CGPoint(x: 27, y: 43), control: CGPoint(x: 30, y: 50))
            pointer.closeSubpath()
            context.fill(pointer, with: .color(Color(red: 0.035, green: 0.16, blue: 0.43)))
        }.accessibilityHidden(true)
    }
}
