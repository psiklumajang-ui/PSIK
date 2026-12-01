/* SIVERENJA — interaksi antarmuka (tanpa dependensi eksternal). */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrf = (document.querySelector('meta[name="csrf"]') || {}).content || "";

  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

  // ---- sidebar
  if (store("sv_collapsed") === "1" && window.innerWidth > 820) document.body.classList.add("collapsed");
  var tg = $("#navToggle");
  if (tg) tg.addEventListener("click", function () {
    if (window.innerWidth <= 820) { document.body.classList.toggle("nav-open"); return; }
    document.body.classList.toggle("collapsed");
    store("sv_collapsed", document.body.classList.contains("collapsed") ? "1" : "0");
  });

  // ---- loading overlay
  var overlay = $("#loading");
  function loading(on, msg) {
    if (!overlay) return;
    overlay.classList.toggle("on", !!on);
    var m = $("#loadingMsg"); if (m && msg) m.textContent = msg;
  }
  $$("form[data-loading]").forEach(function (f) {
    f.addEventListener("submit", function () { loading(true, f.getAttribute("data-loading")); });
  });

  // ---- konfirmasi (modal ringan, tanpa dialog browser)
  var cm = $("#confirmModal"), pendingForm = null;
  $$("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (f.dataset.ok === "1") return;
      e.preventDefault();
      pendingForm = f;
      $("#confirmText").textContent = f.getAttribute("data-confirm");
      cm.classList.add("on");
    });
  });
  if (cm) {
    $("#confirmYes").addEventListener("click", function () {
      cm.classList.remove("on");
      if (pendingForm) { pendingForm.dataset.ok = "1"; if (pendingForm.hasAttribute("data-loading")) loading(true, pendingForm.getAttribute("data-loading")); pendingForm.submit(); }
    });
    $("#confirmNo").addEventListener("click", function () { cm.classList.remove("on"); pendingForm = null; });
  }

  // ---- modal generik
  $$("[data-open]").forEach(function (b) {
    b.addEventListener("click", function (e) { e.preventDefault(); var m = document.getElementById(b.getAttribute("data-open")); if (m) m.classList.add("on"); });
  });
  $$("[data-close]").forEach(function (b) {
    b.addEventListener("click", function (e) { e.preventDefault(); var m = b.closest(".modal"); if (m) m.classList.remove("on"); });
  });
  $$(".modal").forEach(function (m) { m.addEventListener("click", function (e) { if (e.target === m) m.classList.remove("on"); }); });

  // ---- tab (sheet Excel, panel)
  $$("[data-tabs]").forEach(function (box) {
    var btns = $$(".tabs [data-tab]", box);
    btns.forEach(function (b) {
      b.addEventListener("click", function () {
        btns.forEach(function (x) { x.classList.remove("on"); });
        $$(".sheet", box).forEach(function (x) { x.classList.remove("on"); });
        b.classList.add("on");
        var t = box.querySelector('.sheet[data-sheet="' + b.getAttribute("data-tab") + '"]');
        if (t) t.classList.add("on");
      });
    });
  });

  // ---- tabel: pencarian, pengurutan, paginasi sisi klien (class "dt")
  $$("table.dt").forEach(function (tbl) {
    var tbody = tbl.tBodies[0]; if (!tbody) return;
    var rows = $$("tr", tbody);
    var size = parseInt(tbl.getAttribute("data-page") || "0", 10);
    var page = 1, filtered = rows.slice();
    var wrap = tbl.closest(".tbl-wrap") || tbl.parentNode;
    var tools = document.createElement("div"); tools.className = "tbl-tools no-print";
    var inp = document.createElement("input"); inp.type = "search"; inp.placeholder = "Cari dalam tabel…"; inp.style.maxWidth = "260px";
    var info = document.createElement("span"); info.className = "muted"; info.style.fontSize = "12px";
    tools.appendChild(inp); tools.appendChild(info);
    wrap.parentNode.insertBefore(tools, wrap);
    var pager = document.createElement("div"); pager.className = "pager no-print";
    wrap.parentNode.insertBefore(pager, wrap.nextSibling);
    function draw() {
      rows.forEach(function (r) { r.style.display = "none"; });
      var pages = size ? Math.max(1, Math.ceil(filtered.length / size)) : 1;
      if (page > pages) page = pages;
      var show = size ? filtered.slice((page - 1) * size, page * size) : filtered;
      show.forEach(function (r) { r.style.display = ""; tbody.appendChild(r); });
      info.textContent = filtered.length + " baris";
      pager.innerHTML = "";
      if (size && pages > 1) {
        var prev = document.createElement("button"); prev.className = "btn sm"; prev.textContent = "‹ Sebelumnya"; prev.disabled = page <= 1;
        prev.onclick = function () { page--; draw(); };
        var nx = document.createElement("button"); nx.className = "btn sm"; nx.textContent = "Berikutnya ›"; nx.disabled = page >= pages;
        nx.onclick = function () { page++; draw(); };
        var t = document.createElement("span"); t.textContent = "Halaman " + page + " dari " + pages;
        pager.appendChild(prev); pager.appendChild(t); pager.appendChild(nx);
      }
    }
    inp.addEventListener("input", function () {
      var q = inp.value.toLowerCase();
      filtered = rows.filter(function (r) { return r.textContent.toLowerCase().indexOf(q) >= 0; });
      page = 1; draw();
    });
    $$("th", tbl).forEach(function (th, idx) {
      if (th.hasAttribute("data-nosort")) return;
      th.setAttribute("data-sort", "");
      th.addEventListener("click", function () {
        var asc = !th.classList.contains("asc");
        $$("th", tbl).forEach(function (x) { x.classList.remove("asc", "desc"); });
        th.classList.add(asc ? "asc" : "desc");
        filtered.sort(function (a, b) {
          var x = (a.cells[idx] || {}).textContent || "", y = (b.cells[idx] || {}).textContent || "";
          var nx = parseFloat(x.replace(/\./g, "").replace(",", ".").replace(/[^\d.-]/g, "")), ny = parseFloat(y.replace(/\./g, "").replace(",", ".").replace(/[^\d.-]/g, ""));
          var r = (!isNaN(nx) && !isNaN(ny) && /\d/.test(x) && /\d/.test(y)) ? nx - ny : x.localeCompare(y, "id");
          return asc ? r : -r;
        });
        draw();
      });
    });
    draw();
  });

  // ---- pilih semua
  $$("[data-checkall]").forEach(function (c) {
    c.addEventListener("change", function () { $$('input[name="' + c.getAttribute("data-checkall") + '"]').forEach(function (x) { x.checked = c.checked; }); });
  });

  // ---- unggah berkas (drag & drop, banyak berkas sekaligus)
  var SLOT_HINTS = [["TC29", /t[\s._-]*c[\s._-]*29|\b29\b/i], ["TC30", /t[\s._-]*c[\s._-]*30|\b30\b/i], ["TC31", /t[\s._-]*c[\s._-]*31|\b31\b/i],
    ["TC32", /t[\s._-]*c[\s._-]*32|\b32\b/i], ["TC33", /t[\s._-]*c[\s._-]*33|\b33\b/i], ["TUJUAN_SASARAN", /tujuan|sasaran/i],
    ["PENDANAAN_SDM", /pendanaan|sdm|rekap/i], ["IKU_IKI", /iku|iki/i], ["DRAFT_RENJA", /draft|renja|dokumen/i]];
  function guess(name, opts) {
    for (var i = 0; i < SLOT_HINTS.length; i++) if (SLOT_HINTS[i][1].test(name) && opts.indexOf(SLOT_HINTS[i][0]) >= 0) return SLOT_HINTS[i][0];
    return "";
  }
  function sendFiles(url, entries, note, done) {
    var fd = new FormData();
    fd.append("csrf_token", csrf);
    if (note) fd.append("catatan", note);
    entries.forEach(function (e) { fd.append("berkas", e.file, e.file.name); fd.append("slot", e.slot); });
    var xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.setRequestHeader("X-Requested-With", "fetch");
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = function (ev) { if (ev.lengthComputable) loading(true, "Mengunggah… " + Math.round(ev.loaded / ev.total * 100) + "%"); };
    xhr.onload = function () {
      var res = {}; try { res = JSON.parse(xhr.responseText); } catch (e) { res = { pesan: "Respons server tidak valid (" + xhr.status + ")." }; }
      done(xhr.status < 400, res.pesan || "");
    };
    xhr.onerror = function () { done(false, "Koneksi terputus saat mengunggah."); };
    loading(true, "Mengunggah…");
    xhr.send(fd);
  }
  function showMsg(ok, msg) {
    var box = $("#uploadMsg"); if (!box) { return; }
    box.className = "alert " + (ok ? "ok" : "warn"); box.textContent = msg; box.style.display = "";
  }
  var up = $("#uploader");
  if (up) {
    var url = up.getAttribute("data-url");
    var opts = JSON.parse(up.getAttribute("data-slots") || "[]");
    var queue = [], qbox = $("#queue"), sendBtn = $("#sendQueue");
    function renderQueue() {
      qbox.innerHTML = "";
      queue.forEach(function (e, i) {
        var d = document.createElement("div"); d.className = "q";
        var n = document.createElement("span"); n.className = "n"; n.textContent = e.file.name + " (" + Math.round(e.file.size / 1024) + " KB)";
        var s = document.createElement("select");
        var o0 = document.createElement("option"); o0.value = ""; o0.textContent = "— pilih slot berkas —"; s.appendChild(o0);
        opts.forEach(function (o) { var op = document.createElement("option"); op.value = o[0]; op.textContent = o[1]; if (o[0] === e.slot) op.selected = true; s.appendChild(op); });
        s.onchange = function () { e.slot = s.value; };
        var x = document.createElement("button"); x.className = "btn sm"; x.type = "button"; x.textContent = "✕"; x.onclick = function () { queue.splice(i, 1); renderQueue(); };
        d.appendChild(n); d.appendChild(s); d.appendChild(x); qbox.appendChild(d);
      });
      sendBtn.style.display = queue.length ? "" : "none";
    }
    function addFiles(files, slot) {
      Array.prototype.forEach.call(files, function (f) {
        queue.push({ file: f, slot: slot || guess(f.name, opts.map(function (o) { return o[0]; })) });
      });
      renderQueue();
    }
    var big = $("#bigDrop"), bigInput = $("#bigInput");
    function wireDrop(zone, input, slot, immediate) {
      zone.addEventListener("click", function () { input.click(); });
      input.addEventListener("change", function () { handle(input.files, slot, immediate); input.value = ""; });
      ["dragenter", "dragover"].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add("over"); }); });
      ["dragleave", "drop"].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.remove("over"); }); });
      zone.addEventListener("drop", function (e) { handle(e.dataTransfer.files, slot, immediate); });
    }
    function handle(files, slot, immediate) {
      if (!files || !files.length) return;
      if (immediate) {
        var entries = Array.prototype.map.call(files, function (f) { return { file: f, slot: slot }; });
        sendFiles(url, entries, $("#uploadNote") ? $("#uploadNote").value : "", function (ok, msg) { loading(false); store("sv_upmsg", JSON.stringify([ok, msg])); location.reload(); });
      } else addFiles(files, slot);
    }
    if (big) wireDrop(big, bigInput, "", false);
    $$(".drop[data-slot]").forEach(function (z) { wireDrop(z, $("input[type=file]", z), z.getAttribute("data-slot"), true); });
    sendBtn.addEventListener("click", function () {
      if (queue.some(function (e) { return !e.slot; })) { showMsg(false, "Tentukan slot berkas untuk setiap berkas sebelum mengunggah."); return; }
      sendFiles(url, queue, $("#uploadNote") ? $("#uploadNote").value : "", function (ok, msg) { loading(false); store("sv_upmsg", JSON.stringify([ok, msg])); location.reload(); });
    });
    var prev = store("sv_upmsg"); if (prev) { try { var p = JSON.parse(prev); showMsg(p[0], p[1]); } catch (e) {} store("sv_upmsg", ""); }
  }

  // ---- penyegaran otomatis saat ada berkas diproses
  var ar = $("[data-autorefresh]");
  if (ar) setTimeout(function () { location.reload(); }, parseInt(ar.getAttribute("data-autorefresh"), 10) || 4000);

  // ---- jalankan pemeriksaan (pekerjaan latar + polling)
  function poll(jid, after) {
    fetch("/api/jobs/" + jid, { headers: { "Accept": "application/json", "X-Requested-With": "fetch" }, credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j.status === "selesai" || j.status === "gagal") { loading(false); location.href = after + (after.indexOf("?") >= 0 ? "&" : "?") + "job=" + jid; }
        else { loading(true, "Pemeriksaan berjalan… (" + (j.status === "antri" ? "menunggu antrian" : "memproses") + ")"); setTimeout(function () { poll(jid, after); }, 1500); }
      }).catch(function () { setTimeout(function () { poll(jid, after); }, 3000); });
  }
  $$("form[data-job]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      loading(true, "Menjadwalkan pemeriksaan…");
      fetch(f.action, { method: "POST", body: new FormData(f), credentials: "same-origin", headers: { "Accept": "application/json", "X-Requested-With": "fetch" } })
        .then(function (r) { return r.json(); })
        .then(function (res) { if (res.job_id) poll(res.job_id, f.getAttribute("data-job")); else { loading(false); alertBox(res.pesan || "Gagal menjadwalkan pemeriksaan."); } })
        .catch(function () { loading(false); alertBox("Gagal menghubungi server."); });
    });
  });
  var running = $("[data-running-job]");
  if (running) poll(running.getAttribute("data-running-job"), running.getAttribute("data-after"));
  function alertBox(msg) { var b = $("#uploadMsg") || $("#jsMsg"); if (b) { b.className = "alert err"; b.textContent = msg; b.style.display = ""; } }

  // ---- muat preview panel tengah secara lazy
  $$("[data-lazy]").forEach(function (el) {
    fetch(el.getAttribute("data-lazy"), { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (h) {
      el.innerHTML = h;
      $$("[data-tabs]", el).forEach(function (box) {
        var btns = $$(".tabs [data-tab]", box);
        btns.forEach(function (b) { b.addEventListener("click", function () {
          btns.forEach(function (x) { x.classList.remove("on"); }); $$(".sheet", box).forEach(function (x) { x.classList.remove("on"); });
          b.classList.add("on"); var t = box.querySelector('.sheet[data-sheet="' + b.getAttribute("data-tab") + '"]'); if (t) t.classList.add("on");
        }); });
      });
      var hl = el.getAttribute("data-highlight");
      if (hl) { var c = el.querySelector('[data-ref="' + hl + '"]'); if (c) { c.style.outline = "2px solid #c0392b"; c.style.background = "#fff1c2";
        var sh = c.closest(".sheet"); if (sh && !sh.classList.contains("on")) { var name = sh.getAttribute("data-sheet"); var bt = el.querySelector('[data-tab="' + name + '"]'); if (bt) bt.click(); }
        setTimeout(function () {
          var box = c.closest(".tbl-wrap");
          if (box) { box.scrollTop = Math.max(0, c.offsetTop - box.clientHeight / 2); box.scrollLeft = Math.max(0, c.offsetLeft - box.clientWidth / 2); }
        }, 50); } }
    }).catch(function () { el.innerHTML = '<div class="empty">Preview gagal dimuat.</div>'; });
  });

  // ---- opsi kesimpulan BA (disalin ke isian; tetap ditetapkan verifikator)
  var ko = $("#kesOpt"), kt = $("#kesTxt");
  if (ko && kt) ko.addEventListener("change", function () { if (ko.value) kt.value = ko.value; });

  // ---- submit otomatis filter
  $$("form.autosubmit select").forEach(function (s) { s.addEventListener("change", function () { s.form.submit(); }); });
})();
