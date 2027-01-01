(function () {
  var D = window.DATA, $ = function (id) { return document.getElementById(id); };
  var key = 2, down = false, all = false, LIMIT = 40;
  var labels = ["introduced", "got past committee", "passed a chamber", "became law", "more passed inside another law"];
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function fold(s) { return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  function hero() {
    var t = D.totals[$("congress").value], box = $("path");
    $("headline").textContent = "Of " + t[0].toLocaleString() + " bills introduced, " + t[3].toLocaleString() + " became law";
    box.textContent = "";
    t.forEach(function (v, i) {
      if (v === null) return;     // not recorded for this Congress
      var d = el("div", "step"), bar = el("i"), s = el("span");
      bar.style.width = Math.max(100 * v / Math.max(t[0], 1), 0.4) + "%";
      s.append(el("b", "", v.toLocaleString()), " " + labels[i]);
      d.append(bar, s); box.append(d);
    });
  }
  function draw() {
    var q = fold($("q").value.trim()), st = $("state").value, ch = $("chamber").value;
    var rows = D.rows[$("congress").value].filter(function (r) {
      return (!q || fold(r[1] + " " + r[2]).indexOf(q) >= 0) && (!st || r[4] === st) && (!ch || r[6] === ch);
    });
    rows.sort(function (a, b) {
      if (a[key] === null || b[key] === null) return (a[key] === null) - (b[key] === null) || a[2].localeCompare(b[2]);
      var d = typeof a[key] === "string" ? a[key].localeCompare(b[key]) : a[key] - b[key];
      return (down ? -d : d) || a[2].localeCompare(b[2]) || a[1].localeCompare(b[1]);
    });
    var body = $("rows"), shown = all ? rows : rows.slice(0, LIMIT);
    body.textContent = "";
    shown.forEach(function (r) {
      var tr = el("tr"), th = el("th"), a = el("a", "", r[1]);
      th.scope = "row"; a.href = "member/" + r[0] + ".html";
      var where = D.states[r[4]] || r[4];
      if (r[6] === "H" && r[5]) where += " " + r[5];
      th.append(a, el("small", "", (r[6] === "S" ? "Senate" : "House") + ", " + where + ", " + r[3] + (r[12] ? ", partial term" : "")));
      tr.append(th);
      tr.append(el("td", "n score-cell", r[13] === null ? "n/a" : r[13]));
      for (var i = 7; i < 12; i++) tr.append(el("td", i === 8 || i === 9 || i === 11 ? "n more" : "n", r[i] === null ? "n/a" : r[i]));
      body.append(tr);
    });
    $("count").textContent = rows.length
      ? rows.length + (rows.length === 1 ? " member" : " members") + (shown.length < rows.length ? ", showing the first " + shown.length : "")
      : "No members match. Try a shorter name or choose all states.";
    $("all").hidden = shown.length === rows.length;
    document.querySelectorAll("th[data-k]").forEach(function (h) {
      if (+h.dataset.k === key) h.setAttribute("aria-sort", down ? "descending" : "ascending"); else h.removeAttribute("aria-sort");
    });
  }
  ["q", "state", "chamber"].forEach(function (id) { $(id).addEventListener("input", draw); });
  $("congress").addEventListener("input", function () { hero(); draw(); });
  $("all").addEventListener("click", function () { all = true; draw(); });
  document.querySelectorAll("th[data-k] button").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = +b.parentNode.dataset.k;
      down = k === key ? !down : k !== 2; key = k; draw();
    });
  });
  document.querySelector(".filters").addEventListener("submit", function (e) { e.preventDefault(); });
  // Browsers may restore an earlier choice when someone comes back to the page.
  hero(); draw();
})();
