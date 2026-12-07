// 按假设写的，不是真实页面，校准后替换。
// 小红书假设页面共用的脚本：渲染笔记卡片、扫码登录框、提示条、安全验证遮罩，以及按接口结果做出平台式的反应。
// 这里的 fetch 是假设页面「自己」发出的请求，模拟真实页面的行为；适配器只监听这些响应，从不自己发请求。
const S = window.SCENARIO || {};

async function api(path, body) {
  const opts = body === undefined ? {} : {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)};
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  return {status: res.status, data: data};
}

function toast(text) {
  const t = document.createElement("div");
  t.className = "d-toast";
  t.textContent = text;
  document.body.appendChild(t);
}

function showCaptcha() {
  const m = document.createElement("div");
  m.id = "red-captcha";
  m.textContent = "请完成安全验证";
  document.body.appendChild(m);
}

// 接口结果 → 页面反应。返回 true 表示成功。
function react(r, what) {
  const d = r.data || {};
  if (r.status === 461 || d.code === 461) { showCaptcha(); return false; }
  if (d.code === -100) { loginModal("web"); return false; }
  if (d.code === 300013) { toast("操作频繁，请稍后再试"); return false; }
  if (d.success === false) { toast((what || "操作") + "失败：" + (d.msg || "")); return false; }
  return true;
}

function drawQr(version) {
  const c = document.createElement("canvas");
  c.width = 120; c.height = 120;
  const g = c.getContext("2d");
  g.fillStyle = "#fff"; g.fillRect(0, 0, 120, 120);
  g.fillStyle = "#000";
  let seed = version * 7919;
  for (let y = 0; y < 12; y++) {
    for (let x = 0; x < 12; x++) {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      if (seed % 3 === 0) g.fillRect(x * 10, y * 10, 10, 10);
    }
  }
  return c.toDataURL("image/png");
}

// 扫码区：img 是二维码图片元素，box 放状态文字。按 /__qr 的回答切换「等扫码 / 已扫码 / 已过期 / 已确认」。
function pollQr(surface, img, box, onConfirmed) {
  let version = S.qr_version || 1;
  img.src = drawQr(version);
  setInterval(async function () {
    const r = await api("/__qr?surface=" + surface);
    const d = r.data || {};
    if (d.version !== version) { version = d.version; img.src = drawQr(version); }
    box.innerHTML = "";
    img.hidden = d.step === "scanned";
    if (d.step === "scanned") {
      const s = document.createElement("div");
      s.className = "qrcode-status-success";
      s.textContent = "扫码成功，请在手机上确认";
      box.appendChild(s);
    } else if (d.step === "expired") {
      const tip = document.createElement("span");
      tip.textContent = "二维码已过期";
      const b = document.createElement("button");
      b.className = "refresh";
      b.textContent = "点击刷新";
      b.onclick = function () { api("/__qr/refresh", {}); };
      box.appendChild(tip);
      box.appendChild(b);
    } else if (d.step === "confirmed") {
      onConfirmed();
    }
  }, 300);
}

function loginModal(surface) {
  if (document.querySelector(".login-container")) return;
  const m = document.createElement("div");
  m.className = "login-container";
  m.innerHTML = '<div class="title">登录后推荐更懂你的笔记</div><img class="qrcode-img" width="120" height="120"><div class="status"></div>';
  document.body.appendChild(m);
  pollQr(surface, m.querySelector("img"), m.querySelector(".status"), function () { location.reload(); });
}

function noteCard(item) {
  const card = item.note_card || {};
  const s = document.createElement("section");
  s.className = "note-item";
  const href = "/explore/" + item.id + "?xsec_token=" + item.xsec_token;
  s.innerHTML = '<a class="cover" href="' + href + '"><div class="img"></div></a>' +
    '<div class="footer"><a class="title"><span></span></a><div class="author"><span class="name"></span></div></div>';
  s.querySelector(".title span").textContent = card.display_title || "";
  s.querySelector(".author .name").textContent = (card.user || {}).nickname || "";
  return s;
}

// 列表页（推荐、搜索）：先要第一页，滚到底再要下一页。load(page) 返回接口结果。
function feedList(container, load) {
  let page = 0;
  let more = true;
  let busy = false;
  async function next() {
    if (busy || !more) return;
    busy = true;
    page += 1;
    const r = await load(page);
    busy = false;
    if (!react(r, "加载")) { more = false; return; }
    const d = r.data.data || {};
    (d.items || []).forEach(function (it) { if (it.model_type === "note") container.appendChild(noteCard(it)); });
    more = !!d.has_more;
    if (!more) {
      const end = document.createElement("div");
      end.className = "end";
      end.textContent = "没有更多了";
      container.appendChild(end);
    }
  }
  window.addEventListener("scroll", function () {
    if (window.innerHeight + window.scrollY >= document.body.scrollHeight - 300) next();
  });
  return {
    next: next,
    reset: function () { page = 0; more = true; container.innerHTML = ""; return next(); },
  };
}

function sideBar() {
  const bar = document.createElement("ul");
  bar.className = "side-bar";
  if (S.web_login) {
    bar.innerHTML = '<li class="user side-bar-component"><a class="link-wrapper" href="/user/profile/u-me"><span class="channel">我</span></a></li>';
    api("/api/sns/web/v2/user/me");
  } else {
    bar.innerHTML = '<li><button id="login-btn" class="login-btn">登录</button></li>';
    bar.querySelector("button").onclick = function () { loginModal("web"); };
  }
  return bar;
}
