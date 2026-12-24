import SwiftUI

struct SpeechBubbleView: View {
    @ObservedObject var state: AppState

    var body: some View {
        Group {
            if let text = state.statusBubbleText {
                Text(text)
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(
                        Capsule()
                            .fill(CreamTheme.cardBg)
                            .shadow(color: Color.black.opacity(0.13), radius: 5, y: 2)
                    )
                    .overlay(Capsule().stroke(CreamTheme.border, lineWidth: 1))
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct OrbitalArcView: View {
    @ObservedObject var state: AppState
    var onSelectMode: (PetCardMode) -> Void

    var body: some View {
        let counts = state.board?.counts
        let remaining = counts?.remaining ?? 0
        let drafts = counts?.drafts ?? 0
        let sign: CGFloat = state.orbitalFlipDown ? 1.0 : -1.0

        ZStack {
            orbitalButton(
                icon: "checklist",
                label: "今日",
                badge: remaining > 0 ? "\(remaining)" : "✓",
                tint: remaining > 0 ? CreamTheme.sky : CreamTheme.mint
            ) { onSelectMode(.today) }
            .offset(x: -74, y: sign * 12)

            if !state.usesMainApp {
                orbitalButton(
                    icon: "sparkles",
                    label: "AI 整理",
                    badge: drafts > 0 ? "\(drafts)" : nil,
                    tint: CreamTheme.honey
                ) { onSelectMode(.aiCapture) }
                .offset(x: 0, y: sign * 38)

                orbitalButton(
                    icon: "doc.text",
                    label: "周报",
                    badge: nil,
                    tint: CreamTheme.berry
                ) { onSelectMode(.weekly) }
                .offset(x: 74, y: sign * 12)
            }
        }
        .frame(width: 244, height: 118)
    }

    private func orbitalButton(icon: String, label: String, badge: String?, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: icon)
                    .font(.system(size: 11, weight: .bold))
                    .foregroundColor(tint)
                Text(label)
                    .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                if let badge {
                    Text(badge)
                        .font(.system(size: 9.5, weight: .bold, design: .rounded))
                        .foregroundColor(.white)
                        .padding(.horizontal, 5)
                        .padding(.vertical, 1)
                        .background(tint)
                        .clipShape(Capsule())
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(CreamTheme.cardBg)
            .clipShape(Capsule())
            .overlay(Capsule().stroke(tint.opacity(0.45), lineWidth: 1.2))
            .shadow(color: Color(red: 0.45, green: 0.34, blue: 0.22).opacity(0.18), radius: 6, y: 3)
        }
        .buttonStyle(.plain)
    }
}

struct PetContextCardView: View {
    @ObservedObject var state: AppState
    var onAction: (String) -> Void

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 8) {
                actionTile(emoji: "💗", label: "摸头") { onAction("pat") }
                actionTile(emoji: "🍰", label: "喂食") { onAction("eat") }
                actionTile(emoji: "🎵", label: "跳舞") { onAction("dance") }
                actionTile(emoji: "💤", label: "打盹") { onAction("sleep") }
            }

            HStack(spacing: 6) {
                Text("大小")
                    .font(.system(size: 11, weight: .semibold, design: .rounded))
                    .foregroundColor(CreamTheme.muted)
                Spacer()
                sizePill("小", value: 64)
                sizePill("中", value: 84)
                sizePill("大", value: 110)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(CreamTheme.subtleBg)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))

            HStack {
                Text("自主散步与动作")
                    .font(.system(size: 11.5, weight: .medium, design: .rounded))
                    .foregroundColor(CreamTheme.ink)
                Spacer()
                Toggle("", isOn: Binding(get: { state.strollEnabled }, set: { _ in onAction("toggleStroll") }))
                    .labelsHidden()
                    .toggleStyle(.switch)
                    .controlSize(.mini)
            }
            .padding(.horizontal, 6)

            Divider().overlay(CreamTheme.border)

            VStack(spacing: 3) {
                if !state.usesMainApp {
                    menuRow(icon: "sparkles.rectangle.stack", tint: CreamTheme.honey, title: "AI 引擎与定时设置") { onAction("settings") }
                    menuRow(icon: "bell.badge", tint: CreamTheme.coral, title: "立即测试提醒弹窗") { onAction("remind") }
                }
                menuRow(icon: "menubar.arrow.up.rectangle", tint: CreamTheme.sky, title: "隐藏到顶部菜单栏") { onAction("hide") }
                menuRow(icon: "power", tint: CreamTheme.muted, title: "退出懒羊羊") { onAction("quit") }
            }
        }
        .padding(12)
        .frame(width: 218)
        .background(CreamTheme.cardBg)
        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(CreamTheme.border, lineWidth: 1))
    }

    private func actionTile(emoji: String, label: String, tap: @escaping () -> Void) -> some View {
        Button(action: tap) {
            VStack(spacing: 3) {
                Text(emoji).font(.system(size: 17))
                Text(label).font(.system(size: 10, weight: .semibold, design: .rounded)).foregroundColor(CreamTheme.ink)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 7)
            .background(CreamTheme.headerBg)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(CreamTheme.border.opacity(0.8), lineWidth: 0.8))
        }
        .buttonStyle(.plain)
    }

    private func sizePill(_ label: String, value: CGFloat) -> some View {
        let selected = abs(state.petSize - value) < 10
        return Button(action: { state.setPetSize(value) }) {
            Text(label)
                .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                .foregroundColor(selected ? .white : CreamTheme.ink)
                .padding(.horizontal, 9)
                .padding(.vertical, 3)
                .background(selected ? CreamTheme.honey : Color.white)
                .clipShape(Capsule())
        }
        .buttonStyle(.plain)
    }

    private func menuRow(icon: String, tint: Color, title: String, tap: @escaping () -> Void) -> some View {
        Button(action: tap) {
            HStack(spacing: 8) {
                Image(systemName: icon).font(.system(size: 11.5, weight: .semibold)).foregroundColor(tint).frame(width: 18)
                Text(title).font(.system(size: 11.5, weight: .medium, design: .rounded)).foregroundColor(CreamTheme.ink)
                Spacer()
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}
