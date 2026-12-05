
    async function catalogPage() {
        const data = await api("/admin/catalog");
        const profileHint = data.upstream_profiles.length
            ? "relay://" + data.upstream_profiles[0] : "mock://channel-code";
        const channel = (row = {}) => form(row.id ? "编辑渠道" : "新增渠道", [
            input("code", "渠道编码", row.code), input("name", "渠道名称", row.name),
            input("provider", "供应商", row.provider ?? "openai-compatible"),
            input("endpoint", "渠道地址（mock:// 或 relay://）", row.endpoint, { placeholder: profileHint }),
            integer("priority", "优先级", row.priority ?? 100, 0),
            input("quota_hint", "渠道配额", row.quota_hint, { type: "number", min: 0, step: "0.0001", required: false }),
            select("status", "渠道状态", statusOptions(["enabled", "disabled", "faulted"]), row.status ?? "enabled"),
            select("scenario", "模拟结果", statusOptions(["success", "failure", "timeout", "missing_usage", "overrun"]), row.scenario ?? "success"),
        ], async (v) => {
            await api(row.id ? `/admin/channels/${row.id}` : "/admin/channels", row.id ? "PUT" : "POST",
                { ...v, priority: Number(v.priority), quota_hint: v.quota_hint || null,
                    secret_ref: v.endpoint.startsWith("mock://") ? row.secret_ref || null : null });
            await saved();
        });
        const model = (row = {}) => form(row.id ? "编辑模型" : "新增模型", [
            input("code", "模型编码", row.code), input("name", "模型名称", row.name),
            select("kind", "类型", statusOptions(["chat", "embedding", "image"]), row.kind ?? "chat"),
            integer("context_length", "上下文长度", row.context_length ?? 8192), boolean("active", "上架", row.active !== 0),
        ], async (v) => {
            await api(row.id ? `/admin/models/${row.id}` : "/admin/models", row.id ? "PUT" : "POST",
                { ...v, active: v.active === "1", context_length: Number(v.context_length) });
            await saved();
        });
        const mapping = (row = {}) => form("维护渠道模型映射", [
            select("channel_id", "渠道", fieldOptions(data.channels), row.channel_id),
            select("model_id", "模型", fieldOptions(data.models), row.model_id),
            input("upstream_model", "上游模型编码", row.upstream_model), boolean("active", "启用映射", row.active !== 0),
        ], async (v) => {
            await api(`/admin/channels/${v.channel_id}/models/${v.model_id}`, "PUT",
                { upstream_model: v.upstream_model, active: v.active === "1" });
            await saved();
        });
        const channels = [["ID", "id"], ["名称", "name"], ["地址", "endpoint"], ["优先级", "priority"],
            ["状态", (r) => pill(r.status)], ["模拟结果", (r) => r.endpoint.startsWith("mock://") ? pill(r.scenario) : "—"],
            ["操作", (r) => action("编辑", () => channel(r), "quiet")]];
        const models = [["ID", "id"], ["名称", "name"], ["编码", "code"], ["类型", (r) => pill(r.kind)],
            ["上下文", "context_length"], ["上架", (r) => yes(r.active)], ["操作", (r) => action("编辑", () => model(r), "quiet")]];
        const mappings = [["渠道", "channel"], ["模型", "model"], ["上游模型", "upstream_model"],
            ["启用", (r) => yes(r.active)], ["操作", (r) => action("编辑", () => mapping(r), "quiet")]];
        const profileList = data.upstream_profiles.map((name) => "relay://" + name).join("、");
        return heading("渠道与模型", "优先级数值越小越优先") +
            (profileList ? '<p class="notice">已配置上游 ' + escape(profileList) + '</p>' :
                '<p class="notice">当前提供演示渠道。真实转发可在服务端配置上游。</p>') +
            panel("上游渠道", table(channels, data.channels), action("新增渠道", () => channel(), "primary")) +
            panel("模型字典", table(models, data.models), action("新增模型", () => model(), "primary")) +
            panel("渠道模型映射", table(mappings, data.mappings), action("添加映射", () => mapping()));
    }

    async function billingPage() {
        const [orders, ledger, reviewing] = await Promise.all([
            api("/admin/recharge-orders?limit=30"), api(`/admin/ledger?${query("billing", 30)}`), api("/admin/usage?status=review&limit=30"),
        ]);
        const decide = (row, decision) => form(decision === "approved" ? "批准充值" : "拒绝充值",
            [reason(decision === "approved" ? "模拟充值审核通过" : "")], async (v) => {
                await api(`/admin/recharge-orders/${row.id}/decision`, "POST", { ...v, decision });
                await saved("订单已处理");
            });
        const voucher = () => form("发放兑换码", [amount("面值额度")], async (v) => {
            const result = await api("/admin/redeem-codes", "POST", v);
            reveal("兑换码已发放", result.code);
        });
        const adjust = () => form("人工调账", [integer("user_id", "用户 ID"),
            input("delta", "变动额度（调减填负数）", "", { type: "number", step: "0.0001" }),
            input("event_id", "调账单号", localId()), reason()], async (v) => {
            const { user_id, ...data } = v;
            await api(`/admin/users/${user_id}/adjustments`, "POST", data);
            await saved("调账已记入流水");
        });
        const resolve = (row, operation) => {
            const charge = operation === "charge";
            const fields = charge ? [input("amount", `扣费额度（上限 ${row.reserve_amount}）`, "", { type: "number", min: 0, step: "0.0001" }), reason()] : [reason()];
            form(charge ? "按核对结果扣费" : "释放预占", fields, async (v) => {
                await api(`/admin/usage/${row.id}/resolve`, "POST", { action: operation, amount: v.amount ?? null, reason: v.reason });
                await saved("核对已完成");
            });
        };
        const refund = () => form("冲回调用扣费", [integer("record", "调用记录 ID"), reason()], async (v) => {
            await api(`/admin/usage/${v.record}/refund`, "POST", { reason: v.reason });
            await saved("退款已记入流水");
        });
        const controls = (row) => row.status === "pending"
            ? `<div class="actions">${action("批准", () => decide(row, "approved"))}${action("拒绝", () => decide(row, "rejected"), "danger")}</div>`
            : "—";
        const reviews = [["记录 ID", "id"], ["请求编号", "request_id"], ["用户 ID", "user_id"], ["预占额度", "reserve_amount"],
            ["异常代码", "error_code"], ["操作", (r) => `<div class="actions">${action("扣费", () => resolve(r, "charge"))}${action("释放", () => resolve(r, "release"))}</div>`]];
        return heading("账务管理", "", action("冲回扣费", refund) + action("人工调账", adjust) + action("发放兑换码", voucher, "primary")) +
            panel("充值审核", table([["用户", "username"], ...orderColumns, ["操作", controls]], orders)) +
            panel("待核对调用", table(reviews, reviewing)) +
            panel("全站额度流水", table([["用户 ID", "user_id"], ...ledgerColumns], ledger) + paging("billing", ledger.length));
    }

    async function pricingPage() {
        const data = await api("/admin/prices");
        const decimal = (name, label, value, step, min) => input(name, label, value, { type: "number", min, step });
        const publish = () => form("发布价格版本", [
            select("group_id", "用户分组", fieldOptions(data.groups)),
            select("model_id", "模型", fieldOptions(data.models)), boolean("allowed", "允许调用"),
            decimal("input_price", "输入单价 / token", "0.01000000", "0.00000001", 0),
            decimal("output_price", "输出单价 / token", "0.02000000", "0.00000001", 0),
            decimal("multiplier", "倍率", "1.250000", "0.000001", "0.000001"),
        ], async (v) => {
            await api("/admin/prices", "POST", { ...v, group_id: Number(v.group_id), model_id: Number(v.model_id), allowed: v.allowed === "1" });
            await saved("新版本已生效");
        }, "发布版本");
        const groups = [["ID", "id"], ["名称", "name"], ["余额上限", "max_balance"], ["启用", (r) => yes(r.active)]];
        const prices = [["分组", "group_name"], ["模型", "model"], ["版本", "version"], ["授权", (r) => yes(r.allowed)],
            ["输入单价", "input_price"], ["输出单价", "output_price"], ["倍率", "multiplier"], ["发布时间", (r) => date(r.published_at)]];
        return heading("分组与定价", "新版本用于后续调用", action("发布价格", publish, "primary")) +
            panel("用户分组", table(groups, data.groups)) + panel("历史价格版本", table(prices, data.prices));
    }

    async function usersPage() {
        const data = await api(`/admin/users?${query("users", 30)}`);
        const unchanged = [["", "保持当前"]];
        const edit = (row) => form("管理用户", [
            select("status", "账号状态", [...unchanged, ...statusOptions(["active", "restricted", "banned"])]),
            select("role_id", "角色", [...unchanged, ...fieldOptions(data.roles)]),
            select("group_id", "分组", [...unchanged, ...fieldOptions(data.groups)]), reason(),
        ].map((field) => ({ ...field, required: field.name === "reason" })), async (v) => {
            await api(`/admin/users/${row.id}`, "PATCH",
                { status: v.status || null, role_id: Number(v.role_id) || null, group_id: Number(v.group_id) || null, reason: v.reason });
            await saved();
        });
        const group = (row) => form("维护用户分组", [
            input("max_balance", "余额上限", row.max_balance, { type: "number", min: 0, step: ".0001" }),
            boolean("active", "启用分组", row.active), reason(),
        ], async (v) => {
            await api(`/admin/groups/${row.id}`, "PATCH", { ...v, active: v.active === "1" });
            await saved();
        });
        const key = () => form("停用用户令牌", [integer("id", "令牌 ID"), reason()], async (v) => {
            await api(`/admin/keys/${v.id}`, "PATCH", { status: "disabled", reason: v.reason });
            await saved("令牌已停用");
        });
        const members = [["ID", "id"], ["账号", "username"], ["昵称", "nickname"], ["邮箱", "email"], ["手机号", "phone"],
            ["角色", (r) => valueText(roles[r.role])], ["分组", "group_name"], ["状态", (r) => pill(r.status)],
            ["操作", (r) => action("编辑", () => edit(r), "quiet")]];
        const groups = [["ID", "id"], ["分组", "name"], ["额度上限", "max_balance"], ["启用", (r) => yes(r.active)],
            ["操作", (r) => action("编辑", () => group(r), "quiet")]];
        return heading("用户与分组", "", action("停用用户令牌", key)) +
            panel("用户列表", table(members, data.users) + paging("users", data.users.length)) +
            panel("用户分组", table(groups, data.groups));
    }

    async function auditPage() {
        const data = await api(`/admin/audit?${query("audit", 30)}`);
        const columns = [["操作人", "actor"], ["操作", "action"], ["对象", "object_type"], ["对象 ID", "object_id"],
            ["原因", "reason"], ["结果", (r) => pill(r.result)], ["时间", (r) => date(r.created_at)]];
        return heading("审计日志") + panel("操作记录", table(columns, data) + paging("audit", data.length));
    }

    async function reportsPage() {
        const [report, data] = await Promise.all([api(`/admin/reports?${query("reports")}`), api(`/admin/usage?${query("reports", 30)}`)]);
        const financial = user.role !== "channel_admin";
        const percent = (value) => value == null ? "—" : `${number(value)}%`;
        const hiddenColumns = financial ? [] : ["请求编号", "扣费"];
        const columns = callColumns.filter(([name]) => !hiddenColumns.includes(name));
        const summary = [["调用次数", number(report.totals.calls)], ["输入 token", number(report.totals.input_tokens)],
            ["输出 token", number(report.totals.output_tokens)], ["成功率", percent(report.totals.success_rate)]];
        if (financial) summary.push(["净消费额度", valueText(report.totals.net_charge)]);
        const channelColumns = [["渠道", "name"], ["调用数", (r) => number(r.calls)], ["输入 token", (r) => number(r.input_tokens)],
            ["输出 token", (r) => number(r.output_tokens)], ["成功率", (r) => percent(r.success_rate)]];
        if (financial) channelColumns.push(["原始扣费", "gross_charge"]);
        return heading("运营报表", "调用按请求时间统计，净消费按流水时间统计") +
            panel("统计范围", search("reports", financial, financial)) + metrics(summary) +
            panel("渠道统计", table(channelColumns, report.channels)) +
            panel("调用明细", table([["记录 ID", "id"], ...columns], data) + paging("reports", data.length));
    }
