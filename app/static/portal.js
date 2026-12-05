"use strict";

if (document.body.dataset.section === "home" &&
    /^#(overview|keys|usage|wallet|profile|catalog|reports|billing|pricing|users|audit)$/.test(location.hash)) {
    location.replace("/console" + location.hash);
}

const baseUrl = location.origin + "/v1";
document.querySelectorAll("[data-base-url]").forEach((element) => { element.textContent = baseUrl; });
let statusTimer;

document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy], [data-copy-target]");
    if (!button) return;
    const status = document.getElementById("portal-status");
    const value = button.hasAttribute("data-base-copy") ? baseUrl : button.dataset.copy ??
        document.getElementById(button.dataset.copyTarget).textContent;
    try {
        await navigator.clipboard.writeText(value);
        status.textContent = "已复制";
    } catch {
        status.textContent = "无法写入剪贴板，请手动复制";
    }
    status.hidden = false;
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => { status.hidden = true; }, 2400);
});

const groupFilter = document.getElementById("group-filter");
if (groupFilter) {
    const search = document.getElementById("model-search");
    const cards = Array.from(document.querySelectorAll("[data-model]"));
    const groups = new Map();
    document.querySelectorAll("[data-group]").forEach((row) => groups.set(row.dataset.group, row.dataset.groupName));
    groups.forEach((name, code) => groupFilter.add(new Option(name, code)));

    const filter = () => {
        const term = search.value.trim().toLowerCase();
        let found = false;
        for (const card of cards) {
            let groupMatch = false;
            for (const row of card.querySelectorAll("[data-group]")) {
                row.hidden = Boolean(groupFilter.value) && row.dataset.group !== groupFilter.value;
                if (!row.hidden) groupMatch = true;
            }
            card.hidden = !groupMatch || !card.dataset.model.toLowerCase().includes(term);
            if (!card.hidden) found = true;
        }
        document.getElementById("model-empty").hidden = found;
    };
    search.addEventListener("input", filter);
    groupFilter.addEventListener("change", filter);
}
