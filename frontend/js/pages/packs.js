/* 咖啡烘焙曲线台 · 出厂封袋（CR-卢旺达-06 / F08-DR：草稿禁冒充已封签） */
(function () {
  const api = "/api/packs";
  const title = "出厂封袋";
  let rowsCache = [];
  let canWrite = true;

  function detailHtml(r) {
    const verdict = {
      "封袋 id": r.id,
      "pack_no": r.pack_no,
      "batch_no": r.batch_no,
      "bag_code": r.bag_code,
      "当前状态": r.status,
      "徽章": (CF.statusChip(r.badge || r.status)),
      "草稿轨": r.is_draft ? "是（禁止冒充已封签）" : "否",
      "已封签轨": r.is_sealed ? "是（正式绑封袋印/签簿）" : "否",
      "可签发": r.can_sign ? "是" : "否",
      "拒因": r.reject_reason || "（无）",
      "备注条": r.note || "（无）",
      "签发时间": r.signed_at || "（未签发）",
      "签发人": r.sign_actor || "（无）",
      "更新时间": r.updated_at || "",
    };
    return Object.entries(verdict)
      .map(([k, v]) => `<div><b>${CF.escapeHtml(k)}</b>：${typeof v === "string" && v.indexOf("chip") >= 0 ? v : CF.escapeHtml(String(v))}</div>`)
      .join("");
  }

  function renderRegister(rows) {
    rowsCache = rows || [];
    const el = document.getElementById("data-table");
    if (!el) return;
    if (!rowsCache.length) { el.innerHTML = "<p class=\"muted\">暂无封袋记录</p>"; return; }
    const head = ["id", "pack_no", "batch_no", "bag_code", "状态徽章", "拒因/封袋条", "操作"];
    const body = rowsCache.map((r) => {
      const draft = !!r.is_draft;
      const sealed = !!r.is_sealed;
      const reject = r.reject_reason || (draft && /【签发拒因】/.test(r.note || "") ? r.note.replace(/^.*【签发拒因】/, "") : "");
      const signBtn = sealed
        ? `<button type="button" class="btn-mini" disabled>已封签</button>`
        : (canWrite
            ? `<button type="button" class="btn-mini btn-sign" data-act="sign" data-id="${r.id}">签发</button>`
            : `<button type="button" class="btn-mini" disabled title="只读账号不可签发">签发</button>`);
      return `<tr class="${draft ? "row-draft" : ""}">
        <td>${CF.escapeHtml(r.id)}</td>
        <td>${CF.escapeHtml(r.pack_no)}</td>
        <td>${CF.escapeHtml(r.batch_no)}</td>
        <td>${CF.escapeHtml(r.bag_code)}</td>
        <td>${CF.statusChip(r.badge || r.status)}</td>
        <td>${reject ? `<span class="reject-text">${CF.escapeHtml(reject)}</span>` : CF.escapeHtml(r.note || "")}</td>
        <td style="white-space:nowrap">
          ${signBtn}
          <button type="button" class="btn-mini btn-detail" data-act="detail" data-id="${r.id}">详情</button>
        </td>
      </tr>`;
    }).join("");
    el.innerHTML = "<table><thead><tr>" + head.map((h) => `<th>${h}</th>`).join("") + "</tr></thead><tbody>" + body + "</tbody></table>";
  }

  function showDetail(id) {
    const r = rowsCache.find((x) => String(x.id) === String(id));
    const box = document.getElementById("pack-detail");
    if (!r || !box) return;
    box.innerHTML = detailHtml(r);
  }

  async function signPack(id, btn) {
    if (btn) { btn.disabled = true; }
    try {
      const data = await CF.post(`${api}/${id}/sign`, {});
      CF.flash(`封袋 #${id} 签发成功：${data.item && data.item.status ? data.item.status : "已封签"}`, false);
    } catch (ex) {
      // 草稿拒回：错误文案即拒因，钉在封袋条上；刷新后列表「拒因」列与详情徽章同步。
      CF.flash(ex && ex.message ? ex.message : String(ex), true);
    } finally {
      await refresh();
      const box = document.getElementById("pack-detail");
      if (box) { box.innerHTML = '<span class="muted">已刷新；点「详情」核对草稿徽章与拒因。</span>'; }
    }
  }

  async function refresh() {
    const rows = await CF.get(api);
    renderRegister(rows.items || []);
    const sum = await CF.get(api + "/summary");
    const box = document.getElementById("summary-box");
    if (box) box.textContent = JSON.stringify(sum, null, 2);
  }

  function bind() {
    CF.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CF.flash(e, true));

    // 事件委托：签发 / 详情（表格每次刷新都会重建）。
    document.getElementById("data-table").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-act]");
      if (!btn) return;
      const id = btn.dataset.id;
      if (btn.dataset.act === "detail") { showDetail(id); return; }
      if (btn.dataset.act === "sign") { signPack(id, btn).catch((e) => CF.flash(e, true)); }
    });

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CF.post(api, body);
        CF.flash(title + "已写入（草稿条）", false);
        e.target.reset();
        const sel = e.target.querySelector('select[name="status"]');
        if (sel) sel.value = "草稿";
        await refresh();
      } catch (ex) { CF.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CF.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CF.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CF.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await CF.boot(title);
        try { const me = await CF.get("/api/me"); canWrite = !!(me && me.user && me.user.role === "dispatcher"); }
        catch (_) { canWrite = true; }
        await refresh();
      }
      catch (e) { CF.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
