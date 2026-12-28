import SwiftUI
import MapKit
import CoreLocation
import EventKit

struct SettingsView: View {
    var onBackHome: (() -> Void)? = nil
    @ObservedObject var config = DreamConfigStore.shared
    @ObservedObject var collector = SignalCollector.shared

    @State private var testStatus = ""
    @State private var importText = ""

    // 交互反馈：统一提示弹窗 + 保存成功 toast
    @State private var infoAlertTitle = ""
    @State private var infoAlertMessage = ""
    @State private var showInfoAlert = false
    @State private var toastText: String? = nil

    // 服务端配置草稿：改完点「保存」才生效，点「还原」可撤回
    @State private var draftServerURL = ""
    @State private var draftHomeLANURL = ""
    @State private var draftBearerToken = ""

    // 常用地点添加弹窗
    @State private var showAddFenceSheet = false
    @State private var newFenceName = ""
    @State private var newFenceStatusNote = ""
    @State private var newFenceRadius = "200"
    @State private var newFenceIsHome = false
    @State private var newFencePriority = 1
    @State private var showFenceMapPicker = false

    // 常用地点编辑弹窗（使用 .sheet(item:) 确保首帧状态已就绪）
    @State private var editingFence: FencePlace? = nil

    // 快递驿站（服务端 station_fences + 本地地理围栏坐标）
    @State private var stationFences: [StationFence.ServerRecord] = []
    @State private var showAddStationSheet = false
    @State private var newStationName = ""
    @State private var newStationRadius = "150"
    @State private var stationBusy = false
    @State private var stationError: String?
    @State private var showStationMapPicker = false

    // 快递驿站编辑弹窗（使用 .sheet(item:) 确保首帧状态已就绪）
    @State private var editingStation: StationFence.ServerRecord? = nil

    // 短信自动提取状态与测试
    @State private var smsStatus: DreamAPIClient.SmsWatcherStatus?
    @State private var smsTestText = ""
    @State private var smsTestResult: String?

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if let onBackHome {
                    HStack(spacing: 10) {
                        Button(action: onBackHome) {
                            HStack(spacing: 4) {
                                Image(systemName: "chevron.left")
                                    .font(.caption.weight(.bold))
                                Text("返回")
                                    .font(.subheadline.weight(.bold))
                            }
                            .foregroundStyle(DreamTheme.inkPrimary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                            .background(DreamTheme.cardBackground)
                            .clipShape(Capsule())
                            .overlay(Capsule().stroke(DreamTheme.inkBorder, lineWidth: 1))
                        }
                        Spacer()
                        Text("功能与设置")
                            .font(.headline.weight(.bold))
                            .foregroundStyle(DreamTheme.inkPrimary)
                        Spacer()
                        // 右侧占位让标题居中
                        Color.clear.frame(width: 64, height: 1)
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 6)
                }

                Form {
                    // ==================== 上半部分：日常功能 ====================
                    Section {
                        Text("日常功能")
                            .font(.system(size: 13, weight: .bold, design: .rounded))
                            .foregroundStyle(DreamTheme.inkSecondary)
                            .listRowInsets(EdgeInsets(top: 8, leading: 4, bottom: 2, trailing: 4))
                            .listRowBackground(Color.clear)
                    }

                    Section("感知权限与状态") {
                        HStack {
                            Text("当前所在位置标签")
                            Spacer()
                            Text(collector.currentPlaceLabel)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }
                        Button("授权位置（后台感知地点变化）") {
                            if isLocationAuthorized {
                                showInfo("已获得位置权限", "位置权限已就绪，无需重复授权。")
                            } else {
                                collector.requestLocationPermission()
                            }
                        }
                        .buttonStyle(.bordered)
                        Button("授权健康数据（步数 / 心率 / 睡眠 / 运动 / 经期）") {
                            if collector.healthAuthorized {
                                showInfo("已获得健康权限", "健康数据权限已就绪，无需重复授权。")
                            } else {
                                Task {
                                    let ok = await collector.requestHealthPermission()
                                    testStatus = ok ? "健康权限（含运动与经期同步）已就绪" : "健康权限未授予或不可用"
                                }
                            }
                        }
                        .buttonStyle(.bordered)
                        Button("授权日历（今日日程同步）") {
                            if isCalendarAuthorized {
                                showInfo("已获得日历权限", "日历权限已就绪，无需重复授权。")
                            } else {
                                Task {
                                    let ok = await collector.requestCalendarPermission()
                                    if ok {
                                        testStatus = "日历权限已就绪，正在同步..."
                                        do {
                                            try await collector.buildAndSendReport(triggerReason: "manual")
                                            testStatus = "日历权限已就绪并完成同步 ✓"
                                        } catch {
                                            testStatus = "日历权限已就绪，同步失败：\(error.localizedDescription)"
                                        }
                                    } else {
                                        testStatus = "日历权限未授予或不可用"
                                    }
                                }
                            }
                        }
                        .buttonStyle(.bordered)
                        Toggle("灵动岛 / 实时活动", isOn: $config.liveActivityEnabled)
                            .onChange(of: config.liveActivityEnabled) { _, isOn in
                                if isOn {
                                    let state = config.cachedSummary.map(LiveActivityManager.makeState(from:)) ?? LiveActivityManager.placeholderState()
                                    let msg = LiveActivityManager.shared.startOrUpdate(with: state, allowCreate: true)
                                    showInfo(msg.contains("✓") ? "灵动岛已开启" : "灵动岛开启失败", msg)
                                } else {
                                    LiveActivityManager.shared.stop()
                                    showInfo("灵动岛已关闭", "已停止当前实时活动。")
                                }
                            }
                        Button("立即开启 / 刷新灵动岛") {
                            let state = config.cachedSummary.map(LiveActivityManager.makeState(from:)) ?? LiveActivityManager.placeholderState()
                            let msg = LiveActivityManager.shared.startOrUpdate(with: state, allowCreate: true)
                            showInfo(msg.contains("✓") ? "刷新成功" : "刷新失败", msg)
                        }
                        .buttonStyle(.bordered)
                        .disabled(!config.liveActivityEnabled)
                    }

                    Section {
                        HStack {
                            Text("常住城市")
                                .font(.subheadline)
                            Spacer()
                            TextField("如 成都 / 上海", text: $config.homeCity)
                                .multilineTextAlignment(.trailing)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }
                        let activeTotal = config.fences.filter(\.enabled).count + config.stationFences.filter(\.enabled).count
                        HStack {
                            Text("系统监控名额")
                                .font(.caption)
                            Spacer()
                            Text("\(min(activeTotal, 20)) / 20（启用共 \(activeTotal) 个）")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(activeTotal > 20 ? .orange : DreamTheme.inkSecondary)
                        }

                        if config.fences.isEmpty {
                            Text("还没有常用地点，点下面按钮就能添加")
                                .font(.caption)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }

                        ForEach($config.fences) { $f in
                            HStack(spacing: 8) {
                                VStack(alignment: .leading, spacing: 2) {
                                    let displayName = f.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "未命名地点" : f.name
                                    let note = (f.statusNote ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                                    Text(f.isHome ? "🏠 \(displayName)" : (f.priority >= 2 ? "⭐️ \(displayName)" : "📍 \(displayName)"))
                                        .foregroundStyle(DreamTheme.inkPrimary)
                                    Text("\(note.isEmpty ? "" : "状态：\(note) · ")感应范围 \(Int(f.radiusMeters))m · \(f.priority >= 2 ? "常驻优先" : "普通")")
                                        .font(.caption2)
                                        .foregroundStyle(DreamTheme.inkSecondary)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                Button("编辑") {
                                    editingFence = f
                                }
                                .font(.caption2.weight(.semibold))
                                .buttonStyle(.bordered)
                                Button(f.priority >= 2 ? "优先" : "普通") {
                                    f.priority = f.priority >= 2 ? 1 : 2
                                    collector.updateFencesMonitoring(config.fences)
                                }
                                .font(.caption2.weight(.semibold))
                                .buttonStyle(.bordered)
                                Toggle("", isOn: Binding(
                                    get: { f.enabled },
                                    set: { v in
                                        f.enabled = v
                                        collector.updateFencesMonitoring(config.fences)
                                    }
                                ))
                                .labelsHidden()
                            }
                        }
                        .onDelete { idx in
                            config.fences.remove(atOffsets: idx)
                            collector.updateFencesMonitoring(config.fences)
                        }

                        Button {
                            showAddFenceSheet = true
                        } label: {
                            Label("添加常用地点", systemImage: "plus.circle.fill")
                                .font(.subheadline.weight(.semibold))
                        }
                        .buttonStyle(.bordered)
                    } header: {
                        Text("常用地点（家 / 公司 / 常去处）")
                    }

                    Section {
                        if let stationError {
                            Text(stationError).font(.caption).foregroundStyle(.red)
                        }
                        if stationFences.isEmpty {
                            Text("还没有快递驿站，点下面按钮添加")
                                .font(.caption)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }
                        ForEach(stationFences, id: \.id) { f in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(f.name)
                                        .foregroundStyle(DreamTheme.inkPrimary)
                                    Text("提醒范围 \(Int(f.radiusMeters))m")
                                        .font(.caption2)
                                        .foregroundStyle(DreamTheme.inkSecondary)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                Button("编辑") {
                                    editingStation = f
                                }
                                .font(.caption2.weight(.semibold))
                                .buttonStyle(.bordered)
                                Toggle("", isOn: Binding(
                                    get: { f.enabled },
                                    set: { v in Task { await setStationEnabled(f, v) } }
                                ))
                                .labelsHidden()
                            }
                            .swipeActions {
                                Button(role: .destructive) {
                                    Task { await deleteStation(f) }
                                } label: { Label("删除", systemImage: "trash") }
                            }
                        }

                        HStack {
                            Button {
                                showAddStationSheet = true
                            } label: {
                                Label("添加快递驿站", systemImage: "plus.circle.fill")
                                    .font(.subheadline.weight(.semibold))
                            }
                            .buttonStyle(.bordered)
                            Spacer()
                            Button("刷新列表") { Task { await loadStations() } }
                                .font(.caption)
                                .buttonStyle(.bordered)
                        }
                    } header: {
                        Text("快递驿站提醒")
                    }

                    Section {
                        HStack {
                            Text("Mac 短信库守护 (chat.db)")
                            Spacer()
                            if let s = smsStatus {
                                Text(s.running ? "运行中 · 已提取 \(s.ingestedTotal ?? 0) 条" : s.status)
                                    .font(.caption)
                                    .foregroundStyle(s.running ? DreamTheme.sageGreen : DreamTheme.inkSecondary)
                            } else {
                                Text("未查询").font(.caption).foregroundStyle(DreamTheme.inkSecondary)
                            }
                        }
                        TextField("粘贴一条快递短信测试自动入库", text: $smsTestText)
                            .font(.caption)
                        HStack {
                            Button("测试短信入库") {
                                Task { await testSmsIngest() }
                            }
                            .buttonStyle(.bordered)
                            .disabled(smsTestText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !config.isConfigured)
                            Spacer()
                            Button("刷新守护状态") {
                                Task { await loadSmsStatus() }
                            }
                            .font(.caption)
                            .buttonStyle(.bordered)
                        }
                        if let smsTestResult {
                            Text(smsTestResult)
                                .font(.caption2)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }
                    } header: {
                        Text("快递短信自动提取")
                    } footer: {
                        Text("双通道兜底：① iPhone「快捷指令 → 自动化」收到包含取件码/驿站/快递柜的短信时 POST 到 /api/parcels/ingest_sms（出门在外也能秒入库）；② 开启短信转发或 iCloud 信息同步后，Mac 后台自动增量扫描 chat.db。")
                    }

                    // ==================== 下半部分：系统与连接设置 ====================
                    Section {
                        Text("系统与连接设置")
                            .font(.system(size: 13, weight: .bold, design: .rounded))
                            .foregroundStyle(DreamTheme.inkSecondary)
                            .listRowInsets(EdgeInsets(top: 18, leading: 4, bottom: 2, trailing: 4))
                            .listRowBackground(Color.clear)
                    }

                    Section("连接 Mac 服务端") {
                        TextField("Server URL（如 http://100.x.x.x:8795）", text: $draftServerURL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                        TextField("家庭局域网探测地址（可选，如 http://192.168.x.x:8795）", text: $draftHomeLANURL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                        SecureField("Bearer Token", text: $draftBearerToken)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        HStack {
                            Button("测试连接") { Task { await testConn() } }
                                .buttonStyle(.bordered)
                            Spacer()
                            Button("立即上报一次") { Task { await pushNow() } }
                                .buttonStyle(.bordered)
                        }
                        HStack {
                            Button("保存修改") { saveConfigDraft() }
                                .buttonStyle(.borderedProminent)
                                .disabled(!hasConfigChanges)
                            Spacer()
                            Button("恢复已保存的值") { syncConfigDraft() }
                                .buttonStyle(.bordered)
                                .disabled(!hasConfigChanges)
                        }
                        .font(.subheadline)
                        if !collector.homeLANProbeStatus.isEmpty {
                            Text(collector.homeLANProbeStatus)
                                .font(.caption2)
                                .foregroundStyle(DreamTheme.inkSecondary)
                        }
                        if !testStatus.isEmpty {
                            Text(testStatus).font(.caption).foregroundStyle(DreamTheme.inkSecondary)
                        }
                    }

                    Section("快速导入配置（JSON 或 dreamlanding://）") {
                        TextField("粘贴配置串或扫码内容", text: $importText)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        Button("解析并填入") {
                            let ok = config.applyConfigImport(rawText: importText)
                            testStatus = ok ? "配置已导入" : "无法解析，请检查格式"
                            if ok { importText = "" }
                        }
                        .buttonStyle(.bordered)
                    }

                    Section("设备标识") {
                        Text(config.deviceID)
                            .font(.caption.monospaced())
                            .foregroundStyle(DreamTheme.inkSecondary)
                    }
                }
                .scrollContentBackground(.hidden)
            }
            .background(DreamTheme.paperBackground.ignoresSafeArea())
            .toolbar(.hidden, for: .navigationBar)
            .task {
                await loadStations()
                await loadSmsStatus()
            }
            .sheet(isPresented: $showAddFenceSheet) {
                NavigationStack {
                    Form {
                        Section("地点信息") {
                            TextField("地点名称（如 家、公司、健身房）", text: $newFenceName)
                            TextField("状态描述（可选，如 工作中、护理中）", text: $newFenceStatusNote)
                            TextField("感应范围（米，默认 200）", text: $newFenceRadius)
                                .keyboardType(.numberPad)
                            Toggle("标记为「家」", isOn: $newFenceIsHome)
                            Toggle("设为常驻优先（超 20 个时优先保留）", isOn: Binding(
                                get: { newFenceIsHome || newFencePriority >= 2 },
                                set: { newFencePriority = $0 ? 2 : 1 }
                            ))
                        }
                        Section {
                            Button("用我当前所在位置添加") {
                                addFenceHere()
                                showAddFenceSheet = false
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(newFenceName.trimmingCharacters(in: .whitespaces).isEmpty)

                            Button("🗺️ 在地图上搜地址 / 选点添加") {
                                showAddFenceSheet = false
                                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                                    showFenceMapPicker = true
                                }
                            }
                            .buttonStyle(.bordered)
                            .disabled(newFenceName.trimmingCharacters(in: .whitespaces).isEmpty)
                        }
                    }
                    .navigationTitle("添加常用地点")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("取消") { showAddFenceSheet = false }
                        }
                    }
                }
            }
            .sheet(isPresented: $showAddStationSheet) {
                NavigationStack {
                    Form {
                        Section("驿站信息") {
                            TextField("驿站名字（与短信取件地址一致或包含）", text: $newStationName)
                            TextField("提醒范围（米，默认 150）", text: $newStationRadius)
                                .keyboardType(.numberPad)
                        }
                        Section {
                            Button(stationBusy ? "处理中…" : "仅登记驿站名（使用当前坐标）") {
                                Task {
                                    await addStation(coord: nil)
                                    showAddStationSheet = false
                                }
                            }
                            .buttonStyle(.borderedProminent)
                            .disabled(stationBusy || newStationName.trimmingCharacters(in: .whitespaces).isEmpty)

                            Button("🗺️ 在地图上选驿站位置") {
                                showAddStationSheet = false
                                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                                    showStationMapPicker = true
                                }
                            }
                            .buttonStyle(.bordered)
                            .disabled(stationBusy || newStationName.trimmingCharacters(in: .whitespaces).isEmpty)
                        }
                    }
                    .navigationTitle("添加快递驿站")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("取消") { showAddStationSheet = false }
                        }
                    }
                }
            }
            .sheet(isPresented: $showFenceMapPicker) {
                MapCoordinatePickerSheet(
                    title: "选择「\(newFenceName)」位置",
                    initialCenter: collector.currentCoordinate()
                ) { coord in
                    addFenceAt(coord: coord)
                }
            }
            .sheet(isPresented: $showStationMapPicker) {
                MapCoordinatePickerSheet(
                    title: "选择「\(newStationName)」驿站坐标",
                    initialCenter: collector.currentCoordinate()
                ) { coord in
                    Task { await addStation(coord: coord) }
                }
            }
            .sheet(item: $editingFence) { fence in
                EditFenceSheet(
                    fence: fence,
                    currentCoordinate: { collector.currentCoordinate() },
                    onSave: { name, note, radius, isHome, priority, coord in
                        saveFenceEdit(
                            fenceId: fence.id,
                            name: name,
                            note: note,
                            radius: radius,
                            isHome: isHome,
                            priority: priority,
                            coord: coord
                        )
                    },
                    onDelete: {
                        deleteEditingFence(fenceId: fence.id)
                    }
                )
            }
            .sheet(item: $editingStation) { station in
                EditStationSheet(
                    station: station,
                    busy: stationBusy,
                    onSave: { name, radius in
                        Task { await saveStationEdit(station, name: name, radius: radius) }
                    },
                    onDelete: {
                        editingStation = nil
                        Task { await deleteStation(station) }
                    }
                )
            }
            .alert(infoAlertTitle, isPresented: $showInfoAlert) {
                Button("确定", role: .cancel) { }
            } message: {
                Text(infoAlertMessage)
            }
            .overlay(alignment: .bottom) {
                if let t = toastText {
                    Text(t)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 10)
                        .background(Capsule().fill(DreamTheme.inkPrimary.opacity(0.92)))
                        .padding(.bottom, 28)
                        .transition(.opacity)
                        .allowsHitTesting(false)
                }
            }
            .onAppear { syncConfigDraft() }
        }
    }

    // MARK: - 驿站围栏（服务端）
    private func loadStations() async {
        stationError = nil
        do {
            stationFences = try await DreamAPIClient.shared.listStationFences()
        } catch {
            stationError = "驿站围栏载入失败：\(error.localizedDescription)"
        }
    }

    private func addStation(coord: CLLocationCoordinate2D?) async {
        guard !stationBusy else { return }
        let name = newStationName.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        stationBusy = true
        stationError = nil
        defer { stationBusy = false }
        let radius = Double(newStationRadius) ?? 150
        do {
            let item = try await DreamAPIClient.shared.createStationFence(stationName: name, radiusMeters: radius)
            stationFences.append(item)
            let chosen = coord ?? collector.currentCoordinate()
            if let c = chosen {
                if let idx = config.stationFences.firstIndex(where: { $0.serverId == item.id || $0.stationName == item.stationName }) {
                    config.stationFences[idx].serverId = item.id
                    config.stationFences[idx].latitude = c.latitude
                    config.stationFences[idx].longitude = c.longitude
                    config.stationFences[idx].radiusMeters = radius
                    config.stationFences[idx].enabled = true
                } else {
                    config.stationFences.append(
                        StationFence(
                            stationName: item.stationName,
                            latitude: c.latitude,
                            longitude: c.longitude,
                            radiusMeters: radius,
                            enabled: true,
                            serverId: item.id
                        )
                    )
                }
                collector.updateFencesMonitoring(config.fences)
            }
            newStationName = ""
            testStatus = "已添加驿站围栏：\(item.name)"
        } catch {
            stationError = "添加失败：\(error.localizedDescription)"
        }
    }

    private func setStationEnabled(_ f: StationFence.ServerRecord, _ enabled: Bool) async {
        stationError = nil
        do {
            let updated = try await DreamAPIClient.shared.updateStationFence(id: f.id, enabled: enabled)
            if let i = stationFences.firstIndex(where: { $0.id == f.id }) {
                stationFences[i] = updated
            }
        } catch {
            stationError = "切换开关失败：\(error.localizedDescription)"
        }
    }

    private func deleteStation(_ f: StationFence.ServerRecord) async {
        stationError = nil
        do {
            try await DreamAPIClient.shared.deleteStationFence(id: f.id)
            stationFences.removeAll { $0.id == f.id }
            config.stationFences.removeAll { $0.serverId == f.id || $0.stationName == f.name }
            collector.updateFencesMonitoring(config.fences)
            flashToast("已删除驿站")
        } catch {
            stationError = "删除失败：\(error.localizedDescription)"
            flashToast("删除失败：\(error.localizedDescription)")
        }
    }

    private func saveStationEdit(_ f: StationFence.ServerRecord, name rawName: String, radius rawRadius: String) async {
        guard !stationBusy else { return }
        let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        let radius = max(30, Double(rawRadius) ?? f.radiusMeters)
        stationBusy = true
        stationError = nil
        defer { stationBusy = false }
        do {
            let updated = try await DreamAPIClient.shared.updateStationFence(
                id: f.id,
                stationName: name,
                radiusMeters: radius
            )
            if let i = stationFences.firstIndex(where: { $0.id == f.id }) {
                stationFences[i] = updated
            }
            if let li = config.stationFences.firstIndex(where: { $0.serverId == f.id || $0.stationName == f.name }) {
                config.stationFences[li].stationName = updated.name
                config.stationFences[li].radiusMeters = updated.radiusMeters
                collector.updateFencesMonitoring(config.fences)
            }
            editingStation = nil
            testStatus = "已更新驿站：\(updated.name)"
            flashToast("已保存修改 ✓")
        } catch {
            stationError = "更新失败：\(error.localizedDescription)"
            flashToast("保存失败：\(error.localizedDescription)")
        }
    }

    private func saveFenceEdit(
        fenceId: UUID,
        name rawName: String,
        note rawNote: String,
        radius rawRadius: String,
        isHome: Bool,
        priority: Int,
        coord: CLLocationCoordinate2D?
    ) {
        guard let idx = config.fences.firstIndex(where: { $0.id == fenceId }) else {
            editingFence = nil
            return
        }
        let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        let radius = max(50, Double(rawRadius) ?? config.fences[idx].radiusMeters)
        let note = rawNote.trimmingCharacters(in: .whitespacesAndNewlines)
        config.fences[idx].name = name
        config.fences[idx].statusNote = note.isEmpty ? nil : note
        config.fences[idx].radiusMeters = radius
        config.fences[idx].isHome = isHome
        config.fences[idx].priority = isHome ? 2 : priority
        if let c = coord {
            config.fences[idx].latitude = c.latitude
            config.fences[idx].longitude = c.longitude
        }
        collector.updateFencesMonitoring(config.fences)
        editingFence = nil
        testStatus = "已更新地点：\(name)"
        flashToast("已保存修改 ✓")
    }

    private func deleteEditingFence(fenceId: UUID) {
        config.fences.removeAll { $0.id == fenceId }
        collector.updateFencesMonitoring(config.fences)
        editingFence = nil
        testStatus = "已删除常用地点"
        flashToast("已删除地点")
    }

    // MARK: - 交互反馈辅助
    private var isLocationAuthorized: Bool {
        collector.locationStatus == .authorizedAlways || collector.locationStatus == .authorizedWhenInUse
    }

    private var isCalendarAuthorized: Bool {
        let st = EKEventStore.authorizationStatus(for: .event)
        return st == .fullAccess || st == .authorized
    }

    private func showInfo(_ title: String, _ message: String = "") {
        infoAlertTitle = title
        infoAlertMessage = message
        showInfoAlert = true
    }

    private func flashToast(_ text: String) {
        toastText = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) {
            if toastText == text { toastText = nil }
        }
    }

    private var hasConfigChanges: Bool {
        draftServerURL != config.serverURL
            || draftHomeLANURL != config.homeLANURL
            || draftBearerToken != config.bearerToken
    }

    private func syncConfigDraft() {
        draftServerURL = config.serverURL
        draftHomeLANURL = config.homeLANURL
        draftBearerToken = config.bearerToken
    }

    private func saveConfigDraft() {
        config.serverURL = draftServerURL.trimmingCharacters(in: .whitespacesAndNewlines)
        config.homeLANURL = draftHomeLANURL.trimmingCharacters(in: .whitespacesAndNewlines)
        config.bearerToken = draftBearerToken.trimmingCharacters(in: .whitespacesAndNewlines)
        syncConfigDraft()
        flashToast("已保存 ✓")
    }

    private func testConn() async {
        do {
            _ = try await DreamAPIClient.shared.checkHealth()
            _ = try await DreamAPIClient.shared.fetchSummary()
            testStatus = "连接正常 ✓（鉴权与状态拉取均通过）"
        } catch {
            testStatus = "连接失败：\(error.localizedDescription)"
        }
    }

    private func pushNow() async {
        do {
            try await collector.buildAndSendReport(triggerReason: "manual")
            testStatus = "上报成功 ✓（\(collector.lastSyncAt)）"
        } catch {
            testStatus = "上报失败：\(error.localizedDescription)"
        }
    }

    private func loadSmsStatus() async {
        guard config.isConfigured else { return }
        smsStatus = try? await DreamAPIClient.shared.fetchSmsWatcherStatus()
    }

    private func testSmsIngest() async {
        let raw = smsTestText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return }
        do {
            let r = try await DreamAPIClient.shared.ingestSms(text: raw, source: "ios_test")
            smsTestResult = "识别 \(r.parsedCount) 条，新增入库 \(r.insertedCount) 条 ✓"
            if r.insertedCount > 0 { smsTestText = "" }
        } catch {
            smsTestResult = "解析入库失败：\(error.localizedDescription)"
        }
    }

    private func addFenceHere() {
        guard let coord = collector.currentCoordinate() else {
            testStatus = "暂未获取到当前坐标，可直接点「在地图上搜地址 / 选点添加」"
            return
        }
        addFenceAt(coord: coord)
    }

    private func addFenceAt(coord: CLLocationCoordinate2D) {
        let radius = Double(newFenceRadius) ?? 200
        let note = newFenceStatusNote.trimmingCharacters(in: .whitespacesAndNewlines)
        let fence = FencePlace(
            name: newFenceName.trimmingCharacters(in: .whitespaces),
            latitude: coord.latitude,
            longitude: coord.longitude,
            radiusMeters: radius,
            isHome: newFenceIsHome,
            priority: newFenceIsHome ? 2 : newFencePriority,
            statusNote: note.isEmpty ? nil : note
        )
        config.fences.append(fence)
        collector.updateFencesMonitoring(config.fences)
        newFenceName = ""
        newFenceStatusNote = ""
        newFenceIsHome = false
        newFencePriority = 1
        testStatus = "已添加常用地点：\(fence.name)"
    }
}

struct MapCoordinatePickerSheet: View {
    let title: String
    let initialCenter: CLLocationCoordinate2D?
    let onConfirm: (CLLocationCoordinate2D) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var searchQuery = ""
    @State private var searchResults: [MKMapItem] = []
    @State private var region: MKCoordinateRegion
    @State private var isSearching = false

    init(title: String, initialCenter: CLLocationCoordinate2D?, onConfirm: @escaping (CLLocationCoordinate2D) -> Void) {
        self.title = title
        self.initialCenter = initialCenter
        self.onConfirm = onConfirm
        let center = initialCenter ?? CLLocationCoordinate2D(latitude: 39.9042, longitude: 116.4074)  // neutral default map center
        _region = State(initialValue: MKCoordinateRegion(
            center: center,
            span: MKCoordinateSpan(latitudeDelta: 0.01, longitudeDelta: 0.01)
        ))
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                HStack(spacing: 8) {
                    TextField("搜索小区、写字楼、菜鸟驿站…", text: $searchQuery)
                        .textFieldStyle(.roundedBorder)
                        .onSubmit { Task { await runSearch() } }
                    Button(isSearching ? "…" : "搜索") {
                        Task { await runSearch() }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(searchQuery.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                .padding(12)

                if !searchResults.isEmpty {
                    List(searchResults.indices, id: \.self) { idx in
                        let item = searchResults[idx]
                        Button {
                            let c = item.placemark.coordinate
                            region.center = c
                            searchResults = []
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.name ?? "候选地点")
                                    .font(.subheadline.weight(.medium))
                                Text(item.placemark.title ?? "")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                    .frame(maxHeight: 180)
                }

                ZStack {
                    Map(coordinateRegion: $region)
                        .ignoresSafeArea(edges: .bottom)
                    Image(systemName: "mappin.circle.fill")
                        .font(.system(size: 34))
                        .foregroundStyle(.pink)
                        .shadow(radius: 3)
                        .offset(y: -14)
                    VStack {
                        Spacer()
                        Text(String(format: "拖动地图对准中心针：%.5f, %.5f", region.center.latitude, region.center.longitude))
                            .font(.caption2.monospacedDigit())
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(.ultraThinMaterial)
                            .clipShape(Capsule())
                            .padding(.bottom, 16)
                    }
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("确认选点") {
                        onConfirm(region.center)
                        dismiss()
                    }
                }
            }
        }
    }

    private func runSearch() async {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return }
        isSearching = true
        defer { isSearching = false }
        let req = MKLocalSearch.Request()
        req.naturalLanguageQuery = q
        req.region = region
        if let resp = try? await MKLocalSearch(request: req).start() {
            searchResults = Array(resp.mapItems.prefix(6))
            if let first = resp.mapItems.first {
                region.center = first.placemark.coordinate
            }
        }
    }
}

private struct EditFenceSheet: View {
    @Environment(\.dismiss) private var dismiss
    let currentCoordinate: () -> CLLocationCoordinate2D?
    let onSave: (String, String, String, Bool, Int, CLLocationCoordinate2D?) -> Void
    let onDelete: () -> Void

    @State private var name: String
    @State private var statusNote: String
    @State private var radius: String
    @State private var isHome: Bool
    @State private var priority: Int
    @State private var coord: CLLocationCoordinate2D?
    @State private var showMapPicker = false

    // 初始值快照：没有改动时「保存修改」保持灰
    private let origName: String
    private let origNote: String
    private let origRadius: String
    private let origIsHome: Bool
    private let origPriority: Int
    private let origLat: Double
    private let origLon: Double

    private var hasChanges: Bool {
        name.trimmingCharacters(in: .whitespacesAndNewlines) != origName
            || statusNote.trimmingCharacters(in: .whitespacesAndNewlines) != origNote
            || radius.trimmingCharacters(in: .whitespaces) != origRadius
            || isHome != origIsHome
            || priority != origPriority
            || { if let c = coord {
                return abs(c.latitude - origLat) > 1e-7 || abs(c.longitude - origLon) > 1e-7
            } else { return false } }()
    }

    init(
        fence: FencePlace,
        currentCoordinate: @escaping () -> CLLocationCoordinate2D?,
        onSave: @escaping (String, String, String, Bool, Int, CLLocationCoordinate2D?) -> Void,
        onDelete: @escaping () -> Void
    ) {
        self.currentCoordinate = currentCoordinate
        self.onSave = onSave
        self.onDelete = onDelete
        self.origName = fence.name.trimmingCharacters(in: .whitespacesAndNewlines)
        self.origNote = (fence.statusNote ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        self.origRadius = String(Int(fence.radiusMeters))
        self.origIsHome = fence.isHome
        self.origPriority = fence.priority
        self.origLat = fence.latitude
        self.origLon = fence.longitude
        _name = State(initialValue: fence.name)
        _statusNote = State(initialValue: fence.statusNote ?? "")
        _radius = State(initialValue: String(Int(fence.radiusMeters)))
        _isHome = State(initialValue: fence.isHome)
        _priority = State(initialValue: fence.priority)
        _coord = State(initialValue: CLLocationCoordinate2D(latitude: fence.latitude, longitude: fence.longitude))
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("地点信息") {
                    TextField("地点名称（如：家、公司）", text: $name)
                    TextField("状态描述（可选，如 工作中、护理中）", text: $statusNote)
                    TextField("感应范围（米，默认 200）", text: $radius)
                        .keyboardType(.numberPad)
                    Toggle("标记为「家」", isOn: $isHome)
                    Toggle("设为常驻优先（超 20 个时优先保留）", isOn: Binding(
                        get: { isHome || priority >= 2 },
                        set: { priority = $0 ? 2 : 1 }
                    ))
                }
                Section("位置") {
                    if let c = coord {
                        Text(String(format: "当前坐标：%.5f, %.5f", c.latitude, c.longitude))
                            .font(.caption)
                            .foregroundStyle(DreamTheme.inkSecondary)
                    }
                    Button("用我当前所在位置") {
                        if let c = currentCoordinate() {
                            coord = c
                        }
                    }
                    .buttonStyle(.bordered)
                    Button("在地图上重新选点") {
                        showMapPicker = true
                    }
                    .buttonStyle(.bordered)
                }
                Section {
                    Button("保存修改") {
                        onSave(name, statusNote, radius, isHome, priority, coord)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !hasChanges)
                    Button("删除这个地点", role: .destructive) {
                        onDelete()
                    }
                    .buttonStyle(.bordered)
                }
            }
            .navigationTitle("编辑常用地点")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
            }
            .sheet(isPresented: $showMapPicker) {
                MapCoordinatePickerSheet(
                    title: "重新选择「\(name)」位置",
                    initialCenter: coord ?? currentCoordinate()
                ) { picked in
                    coord = picked
                }
            }
        }
    }
}

private struct EditStationSheet: View {
    @Environment(\.dismiss) private var dismiss
    let busy: Bool
    let onSave: (String, String) -> Void
    let onDelete: () -> Void

    @State private var name: String
    @State private var radius: String

    private let origName: String
    private let origRadius: String

    private var hasChanges: Bool {
        name.trimmingCharacters(in: .whitespacesAndNewlines) != origName
            || radius.trimmingCharacters(in: .whitespaces) != origRadius
    }

    init(
        station: StationFence.ServerRecord,
        busy: Bool,
        onSave: @escaping (String, String) -> Void,
        onDelete: @escaping () -> Void
    ) {
        self.busy = busy
        self.onSave = onSave
        self.onDelete = onDelete
        self.origName = station.name.trimmingCharacters(in: .whitespacesAndNewlines)
        self.origRadius = String(Int(station.radiusMeters))
        _name = State(initialValue: station.name)
        _radius = State(initialValue: String(Int(station.radiusMeters)))
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("驿站信息") {
                    TextField("驿站名字（与短信取件地址一致或包含）", text: $name)
                    TextField("提醒范围（米，默认 150）", text: $radius)
                        .keyboardType(.numberPad)
                }
                Section {
                    Button("保存修改") {
                        onSave(name, radius)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy || !hasChanges)
                    Button("删除这个驿站", role: .destructive) {
                        onDelete()
                    }
                    .buttonStyle(.bordered)
                }
            }
            .navigationTitle("编辑快递驿站")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
            }
        }
    }
}
