/*
  测试夹具：按假设写的，不是真实页面，校准后替换。
  抖音假设页面共用的脚本：入口前缀（/c 是创作者中心，/w 是网页版）、读测试服务器上的场景、提示条、
  登录弹窗和二维码、验证码遮罩、页面自己发出的请求。结构只为验证流程逻辑（契约第 23.7 节），不代表真实页面。
*/
window.DY = (function () {
  var base = "/" + location.pathname.split("/")[1];

  function $(id) { return document.getElementById(id); }
  function show(id) { var n = $(id); if (n) { n.hidden = false; } }
  function hide(id) { var n = $(id); if (n) { n.hidden = true; } }

  async function state() {
    var r = await fetch("/__state");
    return r.json();
  }

  async function getJson(path) {
    var r = await fetch(base + path);
    return r.json();
  }

  function toast(text, kind) {
    var t = $("toast");
    t.className = "semi-toast-content" + (kind ? " semi-toast-" + kind : "");
    t.textContent = text;
    t.hidden = false;
  }

  async function send(path, body) {
    var r = await fetch(base + path, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body || {})
    });
    var tag = r.headers.get("x-fixture") || "";
    if (tag === "captcha") { show("captcha_container"); }
    if (tag === "login") { openLogin("web"); }
    if ((r.headers.get("content-type") || "").indexOf("json") < 0) { return null; }
    var data = await r.json();
    if (data.status_code) { toast(data.status_msg || "失败", data.status_code === 2154 ? "" : "error"); }
    return data;
  }

  function qrSrc(version) {
    var colors = ["#111", "#235", "#520", "#052", "#505"];
    var color = colors[version % colors.length];
    var cells = "";
    for (var i = 0; i < 7; i++) {
      for (var j = 0; j < 7; j++) {
        if ((i * 7 + j + version) % 3 === 0) {
          cells += "<rect x='" + (i * 20) + "' y='" + (j * 20) + "' width='20' height='20' fill='" + color + "'/>";
        }
      }
    }
    var svg = "<svg xmlns='http://www.w3.org/2000/svg' width='140' height='140'><rect width='140' height='140' fill='#fff'/>" + cells + "</svg>";
    return "data:image/svg+xml;utf8," + encodeURIComponent(svg);
  }

  // 页面公共部分：登录弹窗、验证码遮罩、提示条。网页版的登录弹窗里左边是二维码。
  function chrome() {
    var box = document.createElement("div");
    box.innerHTML =
      "<article id='douyin_login_comp_flat_panel' hidden>" +
      "  <div role='tablist'><div role='tab'>扫码登录</div><div role='tab'>验证码登录</div></div>" +
      "  <img id='web-qr' aria-label='二维码' width='140' height='140'>" +
      "  <div id='web-scanned' hidden>扫码成功，请在手机上确认</div>" +
      "  <div id='web-expired' hidden>二维码已失效 <span id='web-refresh'>点击刷新</span></div>" +
      "</article>" +
      "<div id='captcha_container' hidden style='position:fixed;inset:0;background:#0008;color:#fff'>请完成下列验证后继续</div>" +
      "<div id='toast' class='semi-toast-content' hidden></div>";
    document.body.appendChild(box);
    $("web-refresh").addEventListener("click", function () { fetch("/__login?surface=web&refresh=1"); });
  }

  var polling = {};

  function poll(surface, ids, onDone) {
    if (polling[surface]) { return; }
    polling[surface] = setInterval(async function () {
      var r = await fetch("/__login?surface=" + surface);
      var s = await r.json();
      var img = $(ids.qr);
      if (img && img.dataset.version !== String(s.qr_version)) {
        img.src = qrSrc(s.qr_version);
        img.dataset.version = String(s.qr_version);
      }
      if (img) { img.hidden = s.step === "expired" || s.step === "scanned"; }
      if (s.step === "scanned") { show(ids.scanned); } else { hide(ids.scanned); }
      if (s.step === "expired") { show(ids.expired); } else { hide(ids.expired); }
      if (s.step === "done") {
        clearInterval(polling[surface]);
        polling[surface] = null;
        onDone();
      }
    }, 250);
  }

  function openLogin(surface) {
    show("douyin_login_comp_flat_panel");
    poll(surface || "web", { qr: "web-qr", scanned: "web-scanned", expired: "web-expired" }, function () { location.reload(); });
  }

  // 网页版页头（照 2026-12-04 真实页面的结构）：#douyin-header 里，登着是链到 /user/self 的头像
  // （a > span[data-e2e=live-avatar] > img），没登录是一个只有「登录」两个字的 div，并且登录框会自己弹出来。
  function nav(s) {
    var header = document.querySelector("header");
    header.id = "douyin-header";
    if (s.web === "done") {
      header.innerHTML = "<a href='" + base + "/user/self'><span data-e2e='live-avatar'><img alt='测试抖音号头像' width='32' height='32' " +
        "src='data:image/svg+xml;utf8,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%2232%22 height=%2232%22/%3E'></span></a>";
    } else {
      header.innerHTML = "<div class='login-entry'><div>登录</div></div>";
      header.querySelector(".login-entry").addEventListener("click", function () { openLogin("web"); });
      if (s.web_popup !== false) { openLogin("web"); }
    }
    if (s.captcha_on_open) { show("captcha_container"); }
  }

  return {
    base: base, $: $, show: show, hide: hide, state: state, getJson: getJson, send: send, toast: toast,
    chrome: chrome, nav: nav, poll: poll, qrSrc: qrSrc, openLogin: openLogin
  };
})();
