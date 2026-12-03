
    "use strict";

    const $ = (id) => document.getElementById(id);
    const actions = new Map();
    const filters = new Map();
    let user = null;
    let csrf = "";
    let view = "overview";
    let authMode = "login";
    let sequence = 0;
    let generation = 0;
    let toastTimer;

    const roles = { user: "普通用户", channel_admin: "渠道管理员", finance: "财务管理员", sysadmin: "系统管理员" };
    const names = {
        active: "正常", restricted: "受限", banned: "已封禁", enabled: "启用", disabled: "停用",
        faulted: "故障", expired: "已过期", pending: "待审批", approved: "已批准", rejected: "已拒绝",
        settled: "已结算", failed: "失败", review: "待核对", reserved: "已预占", dispatching: "处理中",
        recharge: "充值", redeem: "兑换", charge: "扣费", refund: "退款", adjust: "调整",
        success: "成功", failure: "失败", timeout: "超时", missing_usage: "缺少用量", overrun: "用量超限",
        chat: "对话", embedding: "嵌入", image: "图像",
    };
    const common = [["overview", "▦", "总览"], ["keys", "◇", "API Key"], ["usage", "≡", "调用记录"],
        ["wallet", "◫", "额度与流水"], ["profile", "◉", "个人资料"]];
    const extras = {
        channel_admin: [["catalog", "▤", "渠道与模型"], ["reports", "▥", "运营报表"]],
        finance: [["billing", "◫", "账务管理"], ["pricing", "◇", "分组与定价"], ["reports", "▥", "运营报表"]],
        sysadmin: [["users", "◉", "用户与分组"], ["audit", "≡", "审计日志"], ["reports", "▥", "运营报表"]],
    };
    const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
        ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
    const valueText = (value) => value === "" || value == null ? "—" : escape(value);
    const number = (value) => value == null ? "—" : escape(Number(value).toLocaleString("zh-CN"));
    const date = (value) => value ? escape(new Intl.DateTimeFormat("zh-CN", {
        timeZone: "Asia/Shanghai", dateStyle: "short", timeStyle: "medium",
    }).format(new Date(value))) : "—";
    const yes = (value) => value ? "是" : "否";
    const pill = (value) => {
        let tone = "";
        if (["active", "enabled", "approved", "settled", "success"].includes(value)) tone = "good";
        if (["banned", "expired", "failed", "faulted", "rejected"].includes(value)) tone = "bad";
        if (["pending", "review", "restricted", "reserved", "dispatching"].includes(value)) tone = "warn";
        return `<span class="status ${tone}">${escape(names[value] ?? value)}</span>`;
    };

    async function api(url, method = "GET", body, headers = {}) {
        const response = await fetch(url, {
            method, headers: {
                Accept: "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}),
                ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...headers,
            },
            body: body === undefined ? undefined : JSON.stringify(body),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const fields = data.error?.fields?.map((field) => field.field.replace(/^body\./, "")).join("、");
            const message = data.error?.message ?? `请求失败（${response.status}）`;
            throw Object.assign(new Error(fields ? `${message} · ${fields}` : message), { status: response.status, data });
        }
        return data;
    }

    function toast(message) {
        clearTimeout(toastTimer);
        $("toast").textContent = message;
        $("toast").hidden = false;
        toastTimer = setTimeout(() => { $("toast").hidden = true; }, 4000);
    }

    function action(label, callback, style = "secondary") {
        const id = String(++sequence);
        actions.set(id, callback);
        return `<button type="button" class="${style}" data-action="${id}">${escape(label)}</button>`;
    }

    function heading(title, help = "", buttons = "") {
        return `<div class="page-title"><div><h1>${escape(title)}</h1>${help ? `<p>${escape(help)}</p>` : ""}</div>
            ${buttons ? `<div class="actions">${buttons}</div>` : ""}</div>`;
    }

    function panel(title, content, buttons = "") {
        return `<section class="panel"><div class="panel-head"><h2>${escape(title)}</h2>
            ${buttons ? `<div class="actions">${buttons}</div>` : ""}</div>${content}</section>`;
    }

    function metrics(items) {
        return `<div class="metrics">${items.map(([name, value]) => `<div class="metric"><span>${escape(name)}</span><strong>${value}</strong></div>`).join("")}</div>`;
    }

    function table(columns, rows) {
        const headers = columns.map(([title]) => `<th scope="col">${escape(title)}</th>`).join("");
        const records = rows.map((row) => `<tr>${columns.map(([, render]) =>
            `<td>${typeof render === "function" ? render(row) : valueText(row[render])}</td>`).join("")}</tr>`).join("");
        const empty = `<tr><td class="empty" colspan="${columns.length}">暂无记录</td></tr>`;
        return `<div class="table-wrap"><table><thead><tr>${headers}</tr></thead><tbody>${records || empty}</tbody></table></div>`;
    }

    function details(title, html) {
        $("dialog-title").textContent = title;
        $("dialog-content").innerHTML = html;
        if (!$("dialog").open) $("dialog").showModal();
    }

    function fieldMarkup(field) {
        const { name, label, options, value = "", type = "text", required = true, placeholder = "" } = field;
        const attributes = `name="${escape(name)}" ${required ? "required" : ""}`;
        const selected = (Array.isArray(value) ? value : [value]).map(String);
        let input;
        if (options) {
            const list = options.map(([id, text]) => `<option value="${escape(id)}" ${selected.includes(String(id)) ? "selected" : ""}>${escape(text)}</option>`).join("");
            input = `<select ${attributes} ${field.multiple ? 'multiple size="4"' : ""}>${list}</select>`;
        } else if (type === "textarea") {
            input = `<textarea ${attributes} placeholder="${escape(placeholder)}">${escape(value)}</textarea>`;
        } else {
            const min = field.min === undefined ? "" : `min="${field.min}"`;
            const step = field.step === undefined ? "" : `step="${field.step}"`;
            input = `<input ${attributes} type="${type}" value="${escape(value)}" placeholder="${escape(placeholder)}" ${min} ${step}>`;
        }
        return `<label>${escape(label)}${input}</label>`;
    }

    function form(title, fields, callback, submit = "确认") {
        details(title, `<form id="dialog-form" class="form-stack">${fields.map(fieldMarkup).join("")}
            <div class="notice error" role="alert" hidden></div><button class="primary" type="submit">${escape(submit)}</button></form>`);
        $("dialog-form").addEventListener("submit", async (event) => {
            event.preventDefault();
            const node = event.currentTarget;
            const button = node.querySelector("button[type=submit]");
            const error = node.querySelector(".error");
            const data = new FormData(node);
            const values = Object.fromEntries(fields.map(({ name, multiple }) => [name, multiple ? data.getAll(name) : data.get(name)]));
            button.disabled = true;
            error.hidden = true;
            try { await callback(values); }
            catch (failure) { error.textContent = failure.message; error.hidden = false; }
            finally { button.disabled = false; }
        });
    }

    function reveal(title, value) {
        details(title, `<p class="notice">完整内容只显示一次，请立即保存。</p><p class="code">${escape(value)}</p>
            <button class="secondary" type="button" id="copy-value">复制</button>`);
        $("copy-value").addEventListener("click", async () => {
            try { await navigator.clipboard.writeText(value); toast("已复制"); }
            catch { toast("请选中并手动复制"); }
        });
    }

    async function saved(message = "已保存") {
        $("dialog").close();
        toast(message);
        await navigate(view);
    }

    const input = (name, label, value = "", options = {}) => ({ name, label, value, ...options });
    const select = (name, label, options, value = "") => ({ name, label, options, value });
    const fieldOptions = (items) => items.map((item) => [item.id, `${item.name}（${item.id}）`]);
    const statusOptions = (items) => items.map((key) => [key, names[key]]);
    const reason = (value = "") => input("reason", "操作原因", value, { type: "textarea" });
    const amount = (label, value = "", name = "amount") => input(name, label, value, { type: "number", min: 0.0001, step: 0.0001 });
    const integer = (name, label, value = "", min = 1) => input(name, label, value, { type: "number", min });
    const boolean = (name, label, value = true) => select(name, label, [["1", "是"], ["0", "否"]], value ? "1" : "0");
    const localId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;

    const callColumns = [["请求编号", "request_id"], ["模型", "model"], ["渠道", "channel"], ["状态", (r) => pill(r.status)],
        ["输入 / 输出", (r) => `${number(r.input_tokens)} / ${number(r.output_tokens)}`], ["扣费", "charge"], ["时间", (r) => date(r.created_at)]];
    const orderColumns = [["订单号", "order_no"], ["额度", "amount"], ["状态", (r) => pill(r.status)], ["提交时间", (r) => date(r.created_at)]];
    const ledgerColumns = [["类型", (r) => pill(r.kind)], ["变动", "delta"], ["变动前", "balance_before"], ["变动后", "balance_after"],
        ["请求编号", "request_id"], ["原因", "note"], ["时间", (r) => date(r.created_at)]];

    function query(screen, pageSize) {
        const current = { ...(filters.get(screen) ?? {}) };
        if (pageSize) current.limit = pageSize;
        return new URLSearchParams(Object.entries(current).filter(([, value]) => value !== "")).toString();
    }

    function paging(screen, length, pageSize = 30) {
        const current = filters.get(screen) ?? {};
        const offset = Number(current.offset ?? 0);
        if (!offset && length < pageSize) return "";
        const change = (value) => { filters.set(screen, { ...current, offset: value }); return navigate(screen); };
        const previous = offset ? action("上一页", () => change(offset - pageSize)) : "";
        const next = length === pageSize ? action("下一页", () => change(offset + pageSize)) : "";
        return `<div class="pager">${previous}${next}</div>`;
    }

    function search(screen, includeUser, includeKey = true) {
        const current = filters.get(screen) ?? {};
        const fields = [
            ...(includeUser ? [integer("user_id", "用户 ID")] : []),
            ...(includeKey ? [integer("key_id", "令牌 ID")] : []),
            integer("model_id", "模型 ID"), integer("channel_id", "渠道 ID"),
            select("status", "状态", [["", "全部"], ...statusOptions(["settled", "failed", "review", "reserved", "dispatching"])]),
            input("start", "开始日期", "", { type: "date" }), input("end", "结束日期", "", { type: "date" }),
        ];
        return `<div class="panel-body"><form class="filters" data-filter="${screen}">${fields.map((field) =>
            fieldMarkup({ ...field, value: current[field.name] ?? "", required: false })).join("")}
            <button class="primary" type="submit">查询</button>
            ${action("重置", () => { filters.delete(screen); return navigate(screen); }, "quiet")}</form></div>`;
    }

    async function startCall() {
        const models = (await api("/me/models")).filter((model) => model.kind === "chat");
        if (!models.length) { toast("当前分组没有可调用的模型"); return; }
        form("模拟模型调用", [
            input("key", "API Key", "", { type: "password" }),
            select("model", "模型", models.map((model) => [model.code, model.name]), models[0].code),
            input("message", "提示词", "请返回一条测试消息。", { type: "textarea" }),
            integer("max_tokens", "最大输出 token", 80), input("request_id", "请求编号", localId()),
        ], async (v) => {
            let result;
            try {
                result = await api("/v1/chat/completions", "POST",
                    { model: v.model, messages: [{ role: "user", content: v.message }], max_tokens: Number(v.max_tokens) },
                    { Authorization: `Bearer ${v.key}`, "X-Request-ID": v.request_id });
            } catch (failure) {
                if (!failure.data?.request_id) throw failure;
                result = failure.data;
            }
            details("调用结果", `<p class="notice">${escape(names[result.status])} · ${escape(result.request_id)}</p>
                <pre class="code">${escape(JSON.stringify(result, null, 2))}</pre>`);
            await navigate(view);
        }, "发送请求");
    }

    async function overview() {
        const [wallet, calls, keys] = await Promise.all([api("/me/wallet"), api("/me/usage?limit=6"), api("/me/keys")]);
        return heading("工作台", `${user.group_name}分组`, action("模拟模型调用", startCall, "primary")) +
            metrics([["可用额度", valueText(wallet.available)], ["累计消费", valueText(wallet.spent)],
                ["当前预占", valueText(wallet.reserved)], ["启用令牌", number(keys.filter((key) => key.status === "enabled").length)]]) +
            panel("最近调用", table(callColumns, calls), action("查看全部", () => navigate("usage")));
    }

    async function keysPage() {
        const [rows, models] = await Promise.all([api("/me/keys"), api("/me/models")]);
        const issue = () => {
            if (!models.length) { toast("当前分组暂无可授权的模型"); return; }
            form("签发 API Key", [input("name", "令牌名称"), amount("令牌额度上限", "100.0000", "credit_limit"),
                integer("valid_days", "有效期（天）", 30),
                { ...select("model_ids", "授权模型", fieldOptions(models), [models[0].id]), multiple: true }],
            async (v) => {
                const result = await api("/me/keys", "POST", { ...v, valid_days: Number(v.valid_days), model_ids: v.model_ids.map(Number) });
                reveal("API Key 已签发", result.api_key);
                await navigate("keys");
            }, "签发令牌");
        };
        const disable = (row) => form("停用 API Key", [reason("用户主动停用")], async (v) => {
            await api(`/me/keys/${row.id}`, "PATCH", { ...v, status: "disabled" });
            await saved("令牌已停用");
        }, "确认停用");
        const columns = [["名称", "name"], ["前缀", "key_prefix"], ["模型", (r) => valueText(r.models.map((m) => m.name).join("、"))],
            ["额度上限", "credit_limit"], ["已用", "spent"], ["预占", "reserved"], ["状态", (r) => pill(r.status)],
            ["到期时间", (r) => date(r.expires_at)], ["操作", (r) => r.status === "enabled" ? action("停用", () => disable(r), "danger") : "—"]];
        return heading("API Key", "令牌额度与权限独立设置", action("签发令牌", issue, "primary")) + panel("我的令牌", table(columns, rows));
    }

    async function usagePage() {
        const rows = await api(`/me/usage?${query("usage", 30)}`);
        const detail = async (row) => {
            const record = await api(`/me/usage/${encodeURIComponent(row.request_id)}`);
            details("调用详情", `<pre class="code">${escape(JSON.stringify(record, null, 2))}</pre>`);
        };
        return heading("调用记录", "按北京时间筛选", action("模拟模型调用", startCall, "primary")) +
            panel("筛选条件", search("usage", false)) +
            panel("调用明细", table([...callColumns, ["操作", (r) => action("查看", () => detail(r), "quiet")]], rows) + paging("usage", rows.length));
    }

    async function walletPage() {
        const [wallet, orders, rows] = await Promise.all([
            api("/me/wallet"), api("/me/recharge-orders?limit=30"), api(`/me/ledger?${query("wallet", 30)}`),
        ]);
        const request = () => form("申请充值", [amount("充值额度", "10.0000")], async (v) => {
            await api("/me/recharge-orders", "POST", v);
            await saved("充值申请已提交，等待财务审批");
        }, "提交申请");
        const redeem = () => form("兑换额度", [input("code", "兑换码")], async (v) => {
            await api("/me/redemptions", "POST", v);
            await saved("额度已兑换");
        }, "确认兑换");
        return heading("额度与流水", "", action("兑换额度", redeem) + action("申请充值", request, "primary")) +
            metrics([["账面余额", valueText(wallet.balance)], ["可用额度", valueText(wallet.available)], ["累计净入账", valueText(wallet.credited)]]) +
            panel("最近充值订单", table(orderColumns, orders)) +
            panel("额度流水", table(ledgerColumns, rows) + paging("wallet", rows.length));
    }

    async function profilePage() {
        const current = await api("/me");
        const edit = () => form("编辑个人资料", [input("nickname", "昵称", current.nickname),
            input("phone", "手机号", current.phone, { required: false })], async (v) => {
            user = await api("/me", "PATCH", { nickname: v.nickname, phone: v.phone || null });
            renderIdentity();
            await saved();
        });
        const fields = [["账号", current.username], ["昵称", current.nickname], ["邮箱", current.email],
            ["手机号", current.phone], ["角色", roles[current.role]], ["分组", current.group_name], ["状态", names[current.status]]];
        return heading("个人资料", "", action("编辑资料", edit, "primary")) +
            panel("账号信息", table([["字段", "field"], ["内容", "value"]], fields.map(([field, value]) => ({ field, value }))));
    }
