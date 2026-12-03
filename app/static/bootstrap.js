
    const views = { overview, keys: keysPage, usage: usagePage, wallet: walletPage, profile: profilePage,
        catalog: catalogPage, billing: billingPage, pricing: pricingPage, users: usersPage, audit: auditPage, reports: reportsPage };

    function navItems() {
        return [...common, ...(extras[user?.role] ?? [])];
    }

    function renderIdentity() {
        $("nickname").textContent = user.nickname;
        $("role").textContent = roles[user.role] ?? user.role;
        $("avatar").textContent = Array.from(user.nickname)[0] ?? "U";
    }

    async function navigate(target) {
        const item = navItems().find(([id]) => id === target);
        if (!user || !item) return;
        view = target;
        const current = ++generation;
        actions.clear();
        history.replaceState(null, "", `#${target}`);
        $("location").textContent = item[2];
        const nav = ([id, icon, label]) => {
            const selected = id === target;
            return `<button type="button" class="nav-button ${selected ? "active" : ""}" data-view="${id}"
                ${selected ? 'aria-current="page"' : ""}><span class="nav-icon" aria-hidden="true">${icon}</span>${label}</button>`;
        };
        $("navigation").innerHTML = common.map(nav).join("") + (extras[user.role]
            ? `<span class="nav-caption">后台管理</span>${extras[user.role].map(nav).join("")}` : "");
        $("screen").innerHTML = '<div class="notice">正在读取数据…</div>';
        try {
            const page = await views[target]();
            if (current === generation) $("screen").innerHTML = page;
        } catch (failure) {
            if (current !== generation) return;
            if (failure.status === 401) showAuth();
            else $("screen").innerHTML = `<p class="notice error" role="alert">${escape(failure.message)}</p>`;
        }
    }

    function authTab(mode) {
        authMode = mode;
        const registering = mode === "register";
        document.querySelectorAll("[data-auth]").forEach((button) => {
            const active = button.dataset.auth === mode;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        });
        document.querySelectorAll(".registration").forEach((label) => {
            label.hidden = !registering;
            label.querySelector("input").required = registering;
        });
        $("auth-form").elements.password.autocomplete = registering ? "new-password" : "current-password";
        $("auth-submit").textContent = registering ? "创建账号" : "进入管理台";
        $("auth-error").hidden = true;
    }

    function showAuth() {
        user = null;
        csrf = "";
        filters.clear();
        $("boot").hidden = true;
        $("workspace").hidden = true;
        $("auth-view").hidden = false;
        $("auth-form").reset();
        if ($("dialog").open) $("dialog").close();
        authTab("login");
    }

    async function enter(data) {
        user = data.user;
        csrf = data.csrf;
        $("boot").hidden = true;
        $("auth-view").hidden = true;
        $("workspace").hidden = false;
        renderIdentity();
        const desired = location.hash.slice(1);
        await navigate(navItems().some(([id]) => id === desired) ? desired : "overview");
    }

    $("auth-form").addEventListener("submit", async (event) => {
        event.preventDefault();
        const values = Object.fromEntries(new FormData(event.currentTarget));
        const credentials = { username: values.username, password: values.password };
        $("auth-submit").disabled = true;
        $("auth-error").hidden = true;
        try {
            if (authMode === "register") {
                await api("/auth/register", "POST", { ...credentials, email: values.email, nickname: values.nickname });
            }
            await enter(await api("/auth/login", "POST", credentials));
        } catch (failure) {
            $("auth-error").textContent = failure.message;
            $("auth-error").hidden = false;
        } finally {
            $("auth-submit").disabled = false;
        }
    });

    $("close-dialog").addEventListener("click", () => $("dialog").close());
    $("dialog").addEventListener("close", () => { $("dialog-content").textContent = ""; });
    $("switch-account").addEventListener("click", async () => {
        try { await api("/auth/session", "DELETE"); showAuth(); }
        catch (failure) { if (failure.status === 401) showAuth(); else toast(failure.message); }
    });
    document.addEventListener("click", (event) => {
        const target = event.target.closest("button");
        if (!target) return;
        if (target.dataset.auth) authTab(target.dataset.auth);
        if (target.dataset.view) navigate(target.dataset.view);
        const callback = actions.get(target.dataset.action);
        if (callback) Promise.resolve().then(callback).catch((failure) => toast(failure.message));
    });
    document.addEventListener("submit", (event) => {
        const target = event.target;
        if (!target.dataset.filter) return;
        event.preventDefault();
        filters.set(target.dataset.filter, Object.fromEntries(new FormData(target)));
        navigate(target.dataset.filter);
    });
    addEventListener("hashchange", () => navigate(location.hash.slice(1)));
    api("/auth/session").then(enter).catch(showAuth);
