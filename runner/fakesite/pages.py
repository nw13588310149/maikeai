"""假平台站的页面。结构故意接近真实站点：评论异步加载，回复框点开才出现，发送按钮默认禁用。

发布页也照真实平台的样子做：选完文件先「上传」，传完之前发布按钮点不了；发布成功后跳到帖子页。
"""

from __future__ import annotations

import html
import json

CSS = """
body { margin: 0; font-family: "Segoe UI", "PingFang SC", sans-serif; background: #f3f4f6; color: #1f2328; }
header { display: flex; gap: 16px; align-items: center; padding: 12px 20px; background: #fff; border-bottom: 1px solid #e5e7eb; }
header a { color: #1f2328; text-decoration: none; }
main { max-width: 880px; margin: 24px auto; padding: 0 16px 48px; }
.card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 16px; margin-bottom: 12px; }
textarea { width: 100%; min-height: 72px; box-sizing: border-box; padding: 8px; font: inherit; }
button { padding: 6px 14px; font: inherit; cursor: pointer; }
button:disabled { opacity: 0.45; cursor: not-allowed; }
input[type="search"], input[name="q"] { padding: 6px 8px; font: inherit; min-width: 180px; }
.mask {
  position: fixed; inset: 0; background: rgba(20, 24, 28, 0.46);
  display: flex; align-items: center; justify-content: center; z-index: 40;
}
.mask > div { background: #fff; padding: 28px 36px; border-radius: 12px; min-width: 240px; text-align: center; }
.toast {
  position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%);
  background: #1f2328; color: #fff; padding: 10px 16px; border-radius: 8px; z-index: 30;
}
.row { display: flex; gap: 12px; align-items: center; }
.muted { color: #6b7280; font-size: 13px; }
img.avatar { width: 36px; height: 36px; border-radius: 50%; background: #e5e7eb; }
.qr { width: 180px; height: 180px; background: #fff; border: 1px solid #e5e7eb; }
.field { display: block; margin-bottom: 12px; }
.field > span { display: block; margin-bottom: 4px; }
input[type="text"] { width: 100%; box-sizing: border-box; padding: 6px 8px; font: inherit; }
progress { width: 100%; }
.pre { white-space: pre-wrap; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 10px; background: #e5e7eb; font-size: 12px; }
.tag { margin-right: 8px; color: #2563eb; }
"""

COMMENT_JS = r"""
function showToast(id, message) {
  const el = document.querySelector(id);
  if (!el) return;
  el.hidden = false;
  el.textContent = message;
}
async function sendComment(text, parentId, files) {
  const form = new FormData();
  form.append("text", text || "");
  if (parentId) form.append("parent_id", parentId);
  Array.from(files || []).forEach(function (file) { form.append("images", file, file.name); });
  const res = await fetch("/api/posts/" + encodeURIComponent(POST_ID) + "/comments", {
    method: "POST",
    body: form
  });
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (res.status === 429) {
    showToast("[data-testid='toast-rate']", data.error || "操作太频繁");
    return;
  }
  if (!res.ok) {
    showToast("[data-testid='toast-error']", data.error || "发送失败");
    return;
  }
  if (data.ok && data.id) {
    const mine = document.createElement("div");
    mine.setAttribute("data-testid", "comment-mine");
    mine.textContent = data.text || text || (data.image_count ? ("[图片×" + data.image_count + "]") : "[图片]");
    let host = document.querySelector("[data-testid='comment-list']");
    if (parentId) {
      const parent = document.querySelector("[data-comment-id='" + parentId.replace(/'/g, "") + "'] [data-testid='reply-list']");
      if (parent) host = parent;
    }
    host.appendChild(mine);
  }
}
function syncCommentSubmit(input, fileInput, submit) {
  const hasText = input && input.value.trim().length > 0;
  const hasImage = fileInput && fileInput.files && fileInput.files.length > 0;
  submit.disabled = !(hasText || hasImage);
}
function renderComments(comments) {
  const list = document.querySelector("[data-testid='comment-list']");
  comments.forEach(function (c) {
    if (document.querySelector("[data-comment-id='" + c.platform_comment_id + "']")) return;
    const el = document.createElement("div");
    el.className = "card";
    el.setAttribute("data-testid", "comment-item");
    el.setAttribute("data-comment-id", c.platform_comment_id);
    const user = document.createElement("div");
    user.setAttribute("data-testid", "comment-user");
    user.textContent = (c.user && c.user.nickname) || "";
    const body = document.createElement("div");
    body.setAttribute("data-testid", "comment-content");
    body.textContent = c.content || "";
    const meta = document.createElement("div");
    meta.className = "muted";
    meta.textContent = c.created_text || "";
    const reply = document.createElement("button");
    reply.type = "button";
    reply.setAttribute("data-testid", "comment-reply");
    reply.textContent = "回复";
    const box = document.createElement("div");
    box.setAttribute("data-testid", "reply-box");
    box.hidden = true;
    const input = document.createElement("textarea");
    input.setAttribute("data-testid", "reply-input");
    const imageBtn = document.createElement("button");
    imageBtn.type = "button";
    imageBtn.setAttribute("data-testid", "reply-image");
    imageBtn.textContent = "图片";
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "image/*";
    fileInput.setAttribute("data-testid", "reply-image-input");
    fileInput.hidden = true;
    const preview = document.createElement("div");
    preview.setAttribute("data-testid", "reply-image-preview");
    preview.hidden = true;
    const submit = document.createElement("button");
    submit.type = "button";
    submit.setAttribute("data-testid", "reply-submit");
    submit.disabled = true;
    submit.textContent = "回复";
    const replies = document.createElement("div");
    replies.setAttribute("data-testid", "reply-list");
    box.appendChild(input);
    box.appendChild(imageBtn);
    box.appendChild(fileInput);
    box.appendChild(preview);
    box.appendChild(submit);
    reply.addEventListener("click", function () { box.hidden = false; input.focus(); });
    imageBtn.addEventListener("click", function () { fileInput.click(); });
    input.addEventListener("input", function () { syncCommentSubmit(input, fileInput, submit); });
    fileInput.addEventListener("change", function () {
      preview.hidden = !(fileInput.files && fileInput.files.length);
      preview.textContent = fileInput.files && fileInput.files.length ? ("已选 " + fileInput.files.length + " 张图") : "";
      syncCommentSubmit(input, fileInput, submit);
    });
    submit.addEventListener("click", function () {
      const text = input.value.trim();
      const files = fileInput.files;
      if (!text && !(files && files.length)) return;
      sendComment(text, c.platform_comment_id, files);
    });
    el.appendChild(user);
    el.appendChild(body);
    el.appendChild(meta);
    if (!c.parent_comment_id) {
      el.appendChild(reply);
      el.appendChild(box);
    }
    el.appendChild(replies);
    if (c.parent_comment_id) {
      const parent = document.querySelector("[data-comment-id='" + c.parent_comment_id + "'] [data-testid='reply-list']");
      if (parent) parent.appendChild(el);
      else list.appendChild(el);
    } else {
      list.appendChild(el);
    }
  });
}
let pageNo = 1;
async function loadComments() {
  let commentUrl = "/api/posts/" + encodeURIComponent(POST_ID) + "/comments?page=" + pageNo;
  commentUrl += "&t=" + Date.now();
  const res = await fetch(commentUrl);
  const data = await res.json();
  renderComments(data.comments || []);
  const more = document.querySelector("[data-testid='comments-more']");
  if (data.has_more) {
    more.hidden = false;
    more.disabled = false;
  } else {
    more.hidden = true;
  }
}
document.querySelector("[data-testid='comments-more']").addEventListener("click", function () {
  pageNo += 1;
  loadComments();
});
const commentInput = document.querySelector("[data-testid='comment-input']");
const commentSubmit = document.querySelector("[data-testid='comment-submit']");
const commentImageBtn = document.querySelector("[data-testid='comment-image']");
const commentImageInput = document.querySelector("[data-testid='comment-image-input']");
const commentImagePreview = document.querySelector("[data-testid='comment-image-preview']");
commentInput.addEventListener("input", function () {
  syncCommentSubmit(commentInput, commentImageInput, commentSubmit);
});
if (commentImageBtn && commentImageInput) {
  commentImageBtn.addEventListener("click", function () { commentImageInput.click(); });
  commentImageInput.addEventListener("change", function () {
    if (commentImagePreview) {
      commentImagePreview.hidden = !(commentImageInput.files && commentImageInput.files.length);
      commentImagePreview.textContent = commentImageInput.files && commentImageInput.files.length
        ? ("已选 " + commentImageInput.files.length + " 张图") : "";
    }
    syncCommentSubmit(commentInput, commentImageInput, commentSubmit);
  });
}
commentSubmit.addEventListener("click", function () {
  const text = commentInput.value.trim();
  const files = commentImageInput && commentImageInput.files;
  if (!text && !(files && files.length)) return;
  sendComment(text, null, files);
});
loadComments();
"""

DM_JS = r"""
async function loadMessages() {
  const res = await fetch("/api/dm/" + encodeURIComponent(PEER) + "/messages?t=" + Date.now());
  const data = await res.json();
  const list = document.querySelector("[data-testid='dm-list']");
  list.textContent = "";
  (data.messages || []).forEach(function (m) {
    const div = document.createElement("div");
    div.className = "card";
    div.setAttribute("data-testid", m.direction === "out" ? "dm-mine" : "dm-message");
    div.textContent = m.text || "";
    list.appendChild(div);
  });
}
async function sendDm() {
  const input = document.querySelector("[data-testid='dm-input']");
  const text = input.value.trim();
  if (!text) return;
  const res = await fetch("/api/dm/" + encodeURIComponent(PEER) + "/messages", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({text: text})
  });
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (res.status === 429) {
    const el = document.querySelector("[data-testid='toast-rate']");
    el.hidden = false;
    el.textContent = data.error || "操作太频繁";
    return;
  }
  if (!res.ok) {
    const el = document.querySelector("[data-testid='toast-error']");
    el.hidden = false;
    el.textContent = data.error || "发送失败";
    return;
  }
  if (data.ok && data.id) {
    const div = document.createElement("div");
    div.className = "card";
    div.setAttribute("data-testid", "dm-mine");
    div.textContent = data.text || text;
    document.querySelector("[data-testid='dm-list']").appendChild(div);
    input.value = "";
    document.querySelector("[data-testid='dm-submit']").disabled = true;
  }
}
const dmInput = document.querySelector("[data-testid='dm-input']");
const dmSubmit = document.querySelector("[data-testid='dm-submit']");
dmInput.addEventListener("input", function () { dmSubmit.disabled = dmInput.value.trim().length === 0; });
dmSubmit.addEventListener("click", sendDm);
loadMessages();
"""

SEARCH_JS = r"""
const params = new URLSearchParams(location.search);
let searchUrl = "/api/search?q=" + encodeURIComponent(params.get("q") || "");
searchUrl += "&sort=" + encodeURIComponent(params.get("sort") || "general");
searchUrl += "&t=" + Date.now();
fetch(searchUrl)
  .then(function (r) { return r.json(); })
  .then(function (data) {
    const ul = document.querySelector("[data-testid='search-list']");
    (data.items || []).forEach(function (it) {
      const li = document.createElement("li");
      li.className = "card";
      li.setAttribute("data-testid", "search-item");
      const a = document.createElement("a");
      a.setAttribute("data-testid", "search-item-link");
      a.href = it.url;
      a.textContent = it.title || "";
      const p = document.createElement("div");
      p.className = "muted";
      p.textContent = it.content || "";
      li.appendChild(a);
      li.appendChild(p);
      ul.appendChild(li);
    });
  });
"""

INBOX_JS = r"""
fetch("/api/inbox?t=" + Date.now()).then(function (r) { return r.json(); }).then(function (data) {
  const box = document.querySelector("[data-testid='inbox-list']");
  (data.threads || []).forEach(function (t) {
    const a = document.createElement("a");
    a.className = "card";
    a.setAttribute("data-testid", "inbox-thread");
    const uid = (t.peer && t.peer.platform_uid) || "";
    a.href = "/dm/" + encodeURIComponent(uid);
    const last = (t.messages && t.messages.length) ? t.messages[t.messages.length - 1].text : "";
    a.textContent = ((t.peer && t.peer.nickname) || uid) + "：" + last;
    box.appendChild(a);
  });
});
"""

NOTIF_JS = r"""
fetch("/api/notifications?t=" + Date.now()).then(function (r) { return r.json(); }).then(function (data) {
  const box = document.querySelector("[data-testid='notif-list']");
  (data.threads || []).forEach(function (t) {
    (t.messages || []).forEach(function (m) {
      const div = document.createElement("div");
      div.className = "card";
      div.setAttribute("data-testid", "notif-item");
      div.textContent = ((t.peer && t.peer.nickname) || "") + "：" + (m.text || "");
      box.appendChild(div);
    });
  });
});
"""

LOGIN_JS = r"""
const qrImg = document.querySelector("[data-testid='login-qr']");
const qrBox = document.querySelector("[data-testid='login-qr-box']");
const expiredBox = document.querySelector("[data-testid='login-expired']");
const scannedBox = document.querySelector("[data-testid='login-scanned']");
const toQr = document.querySelector("[data-testid='login-to-qr']");
let qrSeq = 1;
let scanned = false;
let expired = false;
let finished = false;
let byButton = false;
let expireTimer = null;
function armExpire() {
  if (QR_EXPIRE_MS <= 0) return;
  clearTimeout(expireTimer);
  expireTimer = setTimeout(function () {
    if (scanned || finished) return;
    expired = true;
    if (qrImg) qrImg.hidden = true;
    expiredBox.hidden = false;
  }, QR_EXPIRE_MS);
}
// 换一张新的二维码：序号加一，图片内容跟着变。
function refreshQr() {
  qrSeq += 1;
  expired = false;
  expiredBox.hidden = true;
  if (qrImg) {
    qrImg.hidden = false;
    qrImg.src = "/login/qr.svg?n=" + qrSeq + "&s=" + SURFACE;
    qrImg.setAttribute("data-seq", String(qrSeq));
  }
  armExpire();
}
function showScanned() {
  scanned = true;
  qrBox.hidden = true;
  scannedBox.hidden = false;
}
function backToQr() {
  scanned = false;
  scannedBox.hidden = true;
  qrBox.hidden = false;
  refreshQr();
}
async function confirmLogin() {
  if (finished) return;
  finished = true;
  const res = await fetch("/api/auth/scan?surface=" + SURFACE, {method: "POST"});
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok || !data.ok) {
    const wall = document.querySelector("[data-testid='login-wall']");
    wall.hidden = false;
    wall.textContent = data.error || "登录态已失效";
    return;
  }
  localStorage.setItem("fake_ls", "from-login");
  location.href = SURFACE === "creator" ? "/creator" : "/";
}
// 「模拟扫码」：先停在「已扫码待确认」，过一会儿自动确认。
document.querySelector("[data-testid='login-scan']").addEventListener("click", function () {
  if (scanned || finished) return;
  byButton = true;
  showScanned();
  setTimeout(confirmLogin, CONFIRM_MS);
});
if (toQr) {
  toQr.addEventListener("click", function () {
    document.querySelector("[data-testid='login-phone']").hidden = true;
    qrBox.hidden = false;
  });
}
document.querySelector("[data-testid='login-refresh']").addEventListener("click", refreshQr);
if (QR_REFRESH_MS > 0) {
  setInterval(function () { if (!scanned && !expired && !finished) refreshQr(); }, QR_REFRESH_MS);
}
armExpire();
// 手机端的动作由控制口模拟（/__control/scan），页面定时问一下现在扫到哪一步了。
setInterval(async function () {
  if (finished || byButton) return;
  let data = {};
  try {
    const res = await fetch("/api/auth/qr/status?surface=" + SURFACE + "&t=" + Date.now());
    data = await res.json();
  } catch (e) { return; }
  if (data.state === "scanned" && !scanned) showScanned();
  if (data.state === "waiting" && scanned) backToQr();
  if (data.state === "confirmed") confirmLogin();
}, 300);
"""

ENGAGE_JS = r"""
function engageToast(id, message) {
  const el = document.querySelector(id);
  if (!el) return;
  el.hidden = false;
  el.textContent = message;
}
// 点赞、收藏、关注共用：点一下切换状态，状态以接口返回的为准。
function bindToggle(testid, url, onText, offText, countId) {
  const btn = document.querySelector("[data-testid='" + testid + "']");
  if (!btn) return;
  btn.addEventListener("click", async function () {
    const want = btn.getAttribute("data-state") !== "on";
    btn.disabled = true;
    let res = null;
    let data = {};
    try {
      res = await fetch(url, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({on: want})
      });
      try { data = await res.json(); } catch (e) { data = {}; }
    } catch (e) {
      btn.disabled = false;
      return;
    }
    btn.disabled = false;
    if (res.status === 429) {
      engageToast("[data-testid='toast-rate']", data.error || "操作太频繁");
      return;
    }
    if (!res.ok) {
      engageToast("[data-testid='toast-error']", data.error || "操作失败");
      return;
    }
    // 接口说成功但没有给出新状态：页面保持原样。
    if (data.ok && typeof data.state === "boolean") {
      btn.setAttribute("data-state", data.state ? "on" : "off");
      btn.setAttribute("aria-pressed", data.state ? "true" : "false");
      btn.textContent = data.state ? onText : offText;
      const count = countId ? document.querySelector("[data-testid='" + countId + "']") : null;
      if (count && typeof data.count === "number") count.textContent = String(data.count);
    }
  });
}
"""

FEED_JS = r"""
const feedList = document.querySelector("[data-testid='feed-list']");
const feedMore = document.querySelector("[data-testid='feed-more']");
const feedEnd = document.querySelector("[data-testid='feed-end']");
let feedPage = FEED_START;
function showCaptcha() {
  if (document.querySelector("[data-testid='captcha-mask']")) return;
  const mask = document.createElement("div");
  mask.className = "mask";
  mask.setAttribute("data-testid", "captcha-mask");
  const box = document.createElement("div");
  box.setAttribute("data-testid", "captcha-dialog");
  box.textContent = "请完成安全验证";
  mask.appendChild(box);
  document.body.appendChild(mask);
}
function renderCard(it) {
  const card = document.createElement("article");
  card.className = "card";
  card.setAttribute("data-testid", "feed-item");
  card.setAttribute("data-post-id", it.platform_item_id);
  card.setAttribute("data-kind", (it.extra && it.extra.kind) || "post");
  const a = document.createElement("a");
  a.setAttribute("data-testid", "feed-item-link");
  a.href = it.url;
  a.textContent = it.title || "";
  const author = document.createElement("div");
  author.className = "muted";
  author.setAttribute("data-testid", "feed-item-author");
  author.setAttribute("data-uid", it.author_uid || "");
  author.textContent = it.author_name || "";
  const summary = document.createElement("div");
  summary.setAttribute("data-testid", "feed-item-summary");
  summary.textContent = it.content || "";
  card.appendChild(a);
  card.appendChild(author);
  card.appendChild(summary);
  feedList.appendChild(card);
}
async function loadFeed() {
  feedMore.disabled = true;
  const res = await fetch("/api/feed?topic=" + encodeURIComponent(FEED_TOPIC) + "&page=" + feedPage + "&t=" + Date.now());
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (res.status === 403 && data.captcha) {
    showCaptcha();
    return;
  }
  if (!res.ok) {
    const el = document.querySelector("[data-testid='toast-error']");
    el.hidden = false;
    el.textContent = data.error || "加载失败";
    return;
  }
  (data.items || []).forEach(renderCard);
  if (data.has_more) {
    feedMore.hidden = false;
    feedMore.disabled = false;
  } else {
    feedMore.hidden = true;
    feedEnd.hidden = false;
  }
}
feedMore.addEventListener("click", function () {
  feedPage += 1;
  loadFeed();
});
loadFeed();
"""

PROBE_JS = r"""
fetch("/api/client-probe", {
  method: "POST",
  headers: {"Content-Type": "application/json"},
  body: JSON.stringify({fake_ls: localStorage.getItem("fake_ls") || ""})
});
"""

PUBLISH_JS = r"""
const pubTitle = document.querySelector("[data-testid='publish-title']");
const pubBody = document.querySelector("[data-testid='publish-body']");
const pubTags = document.querySelector("[data-testid='publish-tags']");
const pubFiles = document.querySelector("[data-testid='publish-files']");
const pubCover = document.querySelector("[data-testid='publish-cover']");
const pubList = document.querySelector("[data-testid='publish-file-list']");
const pubProgress = document.querySelector("[data-testid='publish-progress']");
const pubStatus = document.querySelector("[data-testid='publish-upload-status']");
const pubAi = document.querySelector("[data-testid='publish-declare-ai']");
const pubSubmit = document.querySelector("[data-testid='publish-submit']");
const pubSuccess = document.querySelector("[data-testid='publish-success']");
let uploadRun = 0;
function showToast(id, message) {
  const el = document.querySelector(id);
  if (!el) return;
  el.hidden = false;
  el.textContent = message;
}
function setUpload(state, text, percent) {
  pubStatus.setAttribute("data-state", state);
  pubStatus.textContent = text;
  pubProgress.value = percent;
}
function sizeText(bytes) {
  if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + " MB";
  if (bytes >= 1024) return (bytes / 1024).toFixed(1) + " KB";
  return bytes + " B";
}
function renderChosen(media, cover) {
  pubList.textContent = "";
  media.forEach(function (file) {
    const li = document.createElement("li");
    li.setAttribute("data-testid", "publish-file-item");
    li.textContent = file.name + "（" + sizeText(file.size) + "）";
    pubList.appendChild(li);
  });
  cover.forEach(function (file) {
    const li = document.createElement("li");
    li.setAttribute("data-testid", "publish-cover-item");
    li.textContent = "封面：" + file.name + "（" + sizeText(file.size) + "）";
    pubList.appendChild(li);
  });
}
async function readThrough(file, onBytes) {
  const reader = file.stream().getReader();
  while (true) {
    const step = await reader.read();
    if (step.done) break;
    onBytes(step.value.length);
  }
}
// 选完文件先「上传」：把文件从头到尾读一遍来推进进度，传完之前发布按钮点不了。
async function startUpload() {
  uploadRun += 1;
  const run = uploadRun;
  const media = Array.from(pubFiles.files || []);
  const cover = pubCover.files && pubCover.files[0] ? [pubCover.files[0]] : [];
  pubSubmit.disabled = true;
  renderChosen(media, cover);
  if (media.length === 0) {
    setUpload("idle", "还没有选择图片或视频", 0);
    return;
  }
  const all = media.concat(cover);
  const total = all.reduce(function (sum, file) { return sum + file.size; }, 0) || 1;
  const began = Date.now();
  let loaded = 0;
  setUpload("uploading", "正在上传 1/" + all.length, 0);
  try {
    for (let i = 0; i < all.length; i += 1) {
      await readThrough(all[i], function (count) {
        loaded += count;
        if (run !== uploadRun) return;
        const percent = Math.min(99, Math.floor(loaded * 100 / total));
        setUpload("uploading", "正在上传 " + (i + 1) + "/" + all.length + "（" + percent + "%）", percent);
      });
      if (run !== uploadRun) return;
    }
  } catch (e) {
    if (run === uploadRun) setUpload("error", "上传失败，请重新选择文件", 0);
    return;
  }
  const rest = UPLOAD_MIN_MS - (Date.now() - began);
  if (rest > 0) await new Promise(function (resolve) { setTimeout(resolve, rest); });
  if (run !== uploadRun) return;
  setUpload("done", "上传完成，共 " + all.length + " 个文件", 100);
  pubSubmit.disabled = false;
}
async function submitPost() {
  if (pubSubmit.disabled) return;
  const form = new FormData();
  form.append("title", pubTitle.value);
  form.append("body", pubBody.value);
  form.append("tags", pubTags.value);
  form.append("declare_ai", pubAi.checked ? "1" : "0");
  Array.from(pubFiles.files || []).forEach(function (file) { form.append("files", file, file.name); });
  if (pubCover.files && pubCover.files[0]) form.append("cover", pubCover.files[0], pubCover.files[0].name);
  pubSubmit.disabled = true;
  let res = null;
  let data = {};
  try {
    res = await fetch("/api/publish", {method: "POST", body: form});
    try { data = await res.json(); } catch (e) { data = {}; }
  } catch (e) {
    // 请求没有发出去或者中途断了：不知道平台收没收到，页面保持原样，不提示失败。
    pubSubmit.disabled = false;
    return;
  }
  if (res.status === 429) {
    showToast("[data-testid='toast-rate']", data.error || "操作太频繁");
    pubSubmit.disabled = false;
    return;
  }
  if (!res.ok) {
    showToast("[data-testid='toast-error']", data.error || "发布失败");
    pubSubmit.disabled = false;
    return;
  }
  if (data.ok && data.id) {
    pubSuccess.hidden = false;
    setTimeout(function () { location.href = "/post/" + encodeURIComponent(data.id); }, 400);
    return;
  }
  // 接口说成功但没有给帖子编号：页面保持原样、不跳转。
  pubSubmit.disabled = false;
}
pubFiles.addEventListener("change", startUpload);
pubCover.addEventListener("change", startUpload);
pubSubmit.addEventListener("click", submitPost);
"""


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _mask(captcha: bool) -> str:
    if not captcha:
        return ""
    return (
        '<div class="mask" data-testid="captcha-mask">'
        '<div data-testid="captcha-dialog">请完成安全验证</div></div>'
    )


def _toasts() -> str:
    return (
        '<div class="toast" data-testid="toast-rate" hidden></div>'
        '<div class="toast" data-testid="toast-error" hidden></div>'
    )


def _nav(user: dict | None, q: str = "") -> str:
    if not user:
        return ""
    return (
        "<header data-testid='nav'>"
        "<a href='/'>示例社区</a>"
        "<form action='/search' method='get'>"
        f"<input data-testid='search-input' type='search' name='q' value='{esc(q)}' />"
        "<button data-testid='search-submit' type='submit'>搜索</button>"
        "</form>"
        f"<img class='avatar' data-testid='nav-avatar' alt='' src='/avatar/{esc(user['uid'])}.svg' />"
        f"<span data-testid='nav-nickname'>{esc(user['nickname'])}</span>"
        f"<span data-testid='nav-uid'>{esc(user['uid'])}</span>"
        "<a href='/feed' data-testid='nav-feed'>推荐</a>"
        "<a href='/creator' data-testid='nav-creator'>创作中心</a>"
        "<a href='/publish' data-testid='nav-publish'>发布</a>"
        "<a href='/notifications'>通知</a>"
        "<a href='/inbox'>私信</a>"
        "</header>"
    )


def page(title: str, body: str, *, user: dict | None, captcha: bool, q: str = "", script: str = "") -> str:
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body>"
        f"{_mask(captcha)}{_nav(user, q)}<main>{body}</main>{_toasts()}"
        f"<script>{script}</script></body></html>"
    )


def login_page(*, captcha: bool, show_wall: bool, surface: str = "web", options: dict | None = None) -> str:
    """登录页。surface 是 web（社区）或 creator（创作中心）。

    options 里的时间单位是秒：qr_refresh 二维码多久自动换一张，qr_expire 多久过期（0 不过期），
    confirm_delay 点了「模拟扫码」后在「已扫码待确认」停多久；hide_qr 没有二维码元素，phone_first 默认是手机号登录。
    """
    options = options or {}
    hidden = "" if show_wall else " hidden"
    wall = f"<div data-testid='login-wall'{hidden}>登录态已失效</div>"
    phone_first = bool(options.get("phone_first"))
    qr = ""
    if not options.get("hide_qr"):
        qr = f"<img class='qr' data-testid='login-qr' alt='登录二维码' data-seq='1' src='/login/qr.svg?n=1&amp;s={esc(surface)}' />"
    phone = ""
    if phone_first:
        phone = (
            "<div data-testid='login-phone'>"
            "<p class='muted'>手机号登录（示例里用不了）</p>"
            "<button data-testid='login-to-qr' type='button'>扫码登录</button>"
            "</div>"
        )
    title = "登录创作中心" if surface == "creator" else "登录示例社区"
    body = (
        f"<section class='card' data-testid='login-panel' data-surface='{esc(surface)}'>"
        f"<h1>{title}</h1>"
        f"{phone}"
        f"<div data-testid='login-qr-box'{' hidden' if phone_first else ''}>"
        f"{qr}"
        "<div data-testid='login-expired' hidden>二维码已失效 "
        "<button data-testid='login-refresh' type='button'>点击刷新</button></div>"
        "</div>"
        "<div data-testid='login-scanned' hidden>已扫码，请在手机上确认登录</div>"
        "<p class='muted'>用手机扫码，或在测试里点击下面的按钮。</p>"
        "<button data-testid='login-scan' type='button'>模拟扫码</button>"
        f"{wall}</section>"
    )
    script = (
        f"const SURFACE = {json.dumps(surface)};\n"
        f"const QR_REFRESH_MS = {int(float(options.get('qr_refresh') or 0) * 1000)};\n"
        f"const QR_EXPIRE_MS = {int(float(options.get('qr_expire') or 0) * 1000)};\n"
        f"const CONFIRM_MS = {int(float(options.get('confirm_delay') or 0) * 1000)};\n"
    )
    return page("登录", body, user=None, captcha=captcha, script=script + LOGIN_JS)


def feed_page(user: dict, topic: str, start: int, *, captcha: bool) -> str:
    """推荐流。topic 为空是不分话题的推荐；start 是从第几批开始显示，后面的点「加载更多」接着出。"""
    heading = f"推荐：{esc(topic)}" if topic else "推荐"
    body = (
        f"<h1 data-testid='feed-title'>{heading}</h1>"
        "<div data-testid='feed-list'></div>"
        "<button data-testid='feed-more' type='button' hidden>加载更多</button>"
        "<div class='muted' data-testid='feed-end' hidden>没有更多了</div>"
    )
    script = f"const FEED_TOPIC = {json.dumps(topic)};\nconst FEED_START = {max(1, int(start))};\n" + FEED_JS
    return page("推荐", body, user=user, captcha=captcha, script=script)


def _toggle_button(testid: str, on: bool, on_text: str, off_text: str, uid: str = "") -> str:
    state = "on" if on else "off"
    owner = f" data-uid='{esc(uid)}'" if uid else ""
    return (
        f"<button type='button' data-testid='{testid}'{owner} data-state='{state}' "
        f"aria-pressed='{'true' if on else 'false'}'>{on_text if on else off_text}</button>"
    )


def user_page(user: dict, target: dict, *, following: bool, captcha: bool) -> str:
    """用户主页：昵称、编号、关注按钮。"""
    uid = target["platform_uid"]
    body = (
        "<section class='card' data-testid='user-card'>"
        f"<h1 data-testid='user-name'>{esc(target['nickname'])}</h1>"
        f"<div class='muted' data-testid='user-uid'>{esc(uid)}</div>"
        f"{_toggle_button('user-follow', following, '已关注', '关注', uid)}"
        "</section>"
    )
    script = ENGAGE_JS + "bindToggle('user-follow', " + json.dumps(f"/api/users/{uid}/follow") + ", '已关注', '关注', null);"
    return page(target["nickname"], body, user=user, captcha=captcha, script=script)


def creator_page(user: dict, *, captcha: bool) -> str:
    body = (
        "<section class='card' data-testid='creator-home'>"
        "<h1>创作中心</h1>"
        "<p class='muted'>在这里发布和管理作品。</p>"
        "<a href='/publish'>去发布</a>"
        "</section>"
    )
    return page("创作中心", body, user=user, captcha=captcha)


def home_page(user: dict, *, captcha: bool) -> str:
    body = (
        "<section class='card'>"
        f"<h1>你好，{esc(user['nickname'])}</h1>"
        "<p data-testid='home-hello'>这是示例社区的首页。</p>"
        "<span data-testid='ls-probe'></span>"
        "</section>"
    )
    script = PROBE_JS + "document.querySelector(\"[data-testid='ls-probe']\").textContent = localStorage.getItem('fake_ls') || '';"
    return page("首页", body, user=user, captcha=captcha, script=script)


def search_page(user: dict, q: str, *, captcha: bool) -> str:
    body = (
        f"<h1>搜索：{esc(q)}</h1>"
        "<ul data-testid='search-list'></ul>"
    )
    return page("搜索", body, user=user, captcha=captcha, q=q, script=SEARCH_JS)


def _published_bits(published: dict | None) -> str:
    """发布页发出来的帖子多显示三样：话题、文件个数、「AI 生成」标记。"""
    if not published:
        return ""
    tags = "".join(f"<span class='tag' data-testid='post-tag'>#{esc(tag)}</span>" for tag in published.get("tags") or [])
    count = len(published.get("files") or [])
    bits = f"<div data-testid='post-tags'>{tags}</div>"
    bits += f"<div class='muted' data-testid='post-files' data-count='{count}'>共 {count} 个文件</div>"
    if published.get("declare_ai"):
        bits += "<span class='badge' data-testid='post-ai'>内容由 AI 生成</span>"
    return bits


def _post_actions(post: dict, engaged: dict) -> str:
    """帖子下面的点赞、收藏、关注作者。engaged 是当前账号对这条帖子的状态。"""
    return (
        "<div class='row' data-testid='post-actions'>"
        f"{_toggle_button('post-like', bool(engaged.get('liked')), '已赞', '点赞')}"
        f"<span class='muted' data-testid='post-like-count'>{int(engaged.get('likes') or 0)}</span>"
        f"{_toggle_button('post-favorite', bool(engaged.get('favorited')), '已收藏', '收藏')}"
        f"{_toggle_button('post-follow', bool(engaged.get('following')), '已关注', '关注作者', str(post.get('author_uid') or ''))}"
        "</div>"
    )


def post_page(user: dict, post: dict, *, captcha: bool, published: dict | None = None, engaged: dict | None = None) -> str:
    body = (
        "<article class='card'>"
        f"<h1 data-testid='post-title'>{esc(post['title'])}</h1>"
        f"<div class='muted' data-testid='post-author' data-uid='{esc(post.get('author_uid') or '')}'>{esc(post['author_name'])}</div>"
        f"<div class='pre' data-testid='post-content'>{esc(post['content'])}</div>"
        f"{_published_bits(published)}"
        f"{_post_actions(post, engaged or {})}"
        "</article>"
        "<div data-testid='comment-list'></div>"
        "<button data-testid='comments-more' type='button' hidden>加载更多</button>"
        "<form class='card' data-testid='comment-form' onsubmit='return false'>"
        "<textarea data-testid='comment-input' placeholder='写下评论'></textarea>"
        "<button data-testid='comment-image' type='button'>图片</button>"
        "<input data-testid='comment-image-input' type='file' accept='image/*' hidden />"
        "<div data-testid='comment-image-preview' hidden></div>"
        "<button data-testid='comment-submit' type='button' disabled>发送</button>"
        "</form>"
    )
    post_id = post["platform_item_id"]
    author = str(post.get("author_uid") or "")
    binds = (
        "bindToggle('post-like', " + json.dumps(f"/api/posts/{post_id}/like") + ", '已赞', '点赞', 'post-like-count');\n"
        "bindToggle('post-favorite', " + json.dumps(f"/api/posts/{post_id}/favorite") + ", '已收藏', '收藏', null);\n"
        "bindToggle('post-follow', " + json.dumps(f"/api/users/{author}/follow") + ", '已关注', '关注作者', null);\n"
    )
    script = "const POST_ID = " + json.dumps(post_id) + ";\n" + ENGAGE_JS + binds + COMMENT_JS
    return page(post["title"], body, user=user, captcha=captcha, script=script)


def publish_page(user: dict, *, captcha: bool, upload_min_ms: int) -> str:
    """发布页。upload_min_ms 是「正在上传」至少持续的毫秒数。"""
    body = (
        "<section class='card' data-testid='publish-form'>"
        "<h1>发布内容</h1>"
        "<label class='field'><span>标题</span>"
        "<input data-testid='publish-title' type='text' placeholder='填写标题' /></label>"
        "<label class='field'><span>正文</span>"
        "<textarea data-testid='publish-body' placeholder='写点什么'></textarea></label>"
        "<label class='field'><span>话题</span>"
        "<input data-testid='publish-tags' type='text' placeholder='多个话题用空格分开' /></label>"
        "<label class='field'><span>图片或视频（图文可以选多张图片，视频只选一个）</span>"
        "<input data-testid='publish-files' type='file' multiple accept='image/*,video/*' /></label>"
        "<label class='field'><span>封面（可不选）</span>"
        "<input data-testid='publish-cover' type='file' accept='image/*' /></label>"
        "<ul data-testid='publish-file-list'></ul>"
        "<progress data-testid='publish-progress' max='100' value='0'></progress>"
        "<div class='muted' data-testid='publish-upload-status' data-state='idle'>还没有选择图片或视频</div>"
        "<label class='field'><input data-testid='publish-declare-ai' type='checkbox' /> 内容由 AI 生成</label>"
        "<button data-testid='publish-submit' type='button' disabled>发布</button>"
        "<div class='muted' data-testid='publish-success' hidden>发布成功，正在打开帖子页</div>"
        "</section>"
    )
    script = f"const UPLOAD_MIN_MS = {int(upload_min_ms)};\n" + PUBLISH_JS
    return page("发布内容", body, user=user, captcha=captcha, script=script)


def dm_page(user: dict, uid: str, *, captcha: bool) -> str:
    body = (
        f"<h1>与 {esc(uid)} 的私信</h1>"
        "<div data-testid='dm-list'></div>"
        "<form class='card' onsubmit='return false'>"
        "<textarea data-testid='dm-input' placeholder='写一条私信'></textarea>"
        "<button data-testid='dm-submit' type='button' disabled>发送</button>"
        "</form>"
    )
    script = "const PEER = " + json.dumps(uid) + ";\n" + DM_JS
    return page("私信", body, user=user, captcha=captcha, script=script)


def inbox_page(user: dict, *, captcha: bool) -> str:
    body = "<h1>私信</h1><div data-testid='inbox-list'></div>"
    return page("私信列表", body, user=user, captcha=captcha, script=INBOX_JS)


def notifications_page(user: dict, *, captcha: bool) -> str:
    body = "<h1>通知</h1><div data-testid='notif-list'></div>"
    return page("通知", body, user=user, captcha=captcha, script=NOTIF_JS)


def missing_page(user: dict, *, captcha: bool) -> str:
    body = (
        "<section class='card' data-testid='post-missing'>"
        "<h1>内容不存在或已删除</h1>"
        "<p class='muted'>这条内容已经找不到了。</p>"
        "</section>"
    )
    return page("内容不存在", body, user=user, captcha=captcha)
