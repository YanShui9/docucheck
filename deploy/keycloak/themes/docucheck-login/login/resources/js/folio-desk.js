(() => {
  "use strict";

  const folio = document.querySelector(".folio");
  const form = document.getElementById("kc-form-login");
  const submit = document.getElementById("kc-login");
  const feedback = document.getElementById("form-feedback");
  const desk = document.getElementById("desk");
  const seal = document.getElementById("seal");
  const sealHome = document.getElementById("seal-home");
  const sealTopDot = document.getElementById("seal-top-dot");
  const inkPad = document.getElementById("ink-pad");
  const inkLidBtn = document.getElementById("ink-lid");
  const inkDimple = document.getElementById("ink-dimple");
  const inkLidBadge = document.getElementById("ink-lid-badge");
  const inkStop0 = document.getElementById("ink-stop-0");
  const inkStop1 = document.getElementById("ink-stop-1");
  const inkStop2 = document.getElementById("ink-stop-2");
  const colorBar = document.getElementById("color-bar");
  const colorSwatches = Array.from(document.querySelectorAll(".color-swatch"));
  const colorBarLabel = document.getElementById("color-bar-label");
  const clearBar = document.getElementById("clear-bar");
  const clearBarLabel = document.getElementById("clear-bar-label");
  const imprintLayer = document.getElementById("imprint-layer");
  const slip = document.getElementById("slip");
  const slipNo = document.getElementById("slip-no");
  const slipSpot = document.getElementById("slip-spot");
  const slipSealSlot = document.getElementById("slip-seal-slot");
  const slipSignature = document.getElementById("slip-signature");
  const reviewRow = document.getElementById("review-row");
  const reviewVal = document.getElementById("review-val");
  const slipQuote = document.getElementById("slip-quote");
  const hint = document.getElementById("desk-hint");

  const usernameInput = document.getElementById("username");
  const passwordInput = document.getElementById("password");
  const usernameField = document.querySelector('[data-field="username"]');
  const passwordField = document.querySelector('[data-field="password"]');
  const usernameRow = slip.querySelector('[data-row="username"]');
  const passwordRow = slip.querySelector('[data-row="password"]');

  const deskQuery = window.matchMedia(
    "(min-width: 1160px) and (min-height: 660px) and (pointer: fine)"
  );
  const motionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  const SEAL_SIZE = 64;
  const FLY_MS = 340;
  const CHAIN_FLY_MS = 240;
  const PRESS_IN_MS = 75;
  const LIFT_MS = 105;
  const MAX_FREE_IMPRINTS = 10;
  const INK_STEP = 0.17;

  const HINT_DEFAULT = "轻点纸面盖章";
  const HINT_LOW_INK = "墨色渐淡 · 点印泥蘸墨";
  const FACE_LABELS = {
    round: "圆章 · 已核",
    rect: "方章 · 原文已对",
    square: "白文 · 审核无误",
  };

  const INK_PALETTES = {
    cobalt: {
      name: "钴蓝",
      color: "#1f4aa0",
      stops: ["#2d5bb4", "#1d4696", "#132f69"],
      dimple: "#0e2554",
    },
    teal: {
      name: "青黛",
      color: "#186b86",
      stops: ["#2585a3", "#186b86", "#104c61"],
      dimple: "#0b3847",
    },
    ochre: {
      name: "暖赭",
      color: "#b8562b",
      stops: ["#cf6d40", "#b8562b", "#8a3c1b"],
      dimple: "#692c12",
    },
    pine: {
      name: "松绿",
      color: "#1d6f42",
      stops: ["#2b8a55", "#1d6f42", "#124c2c"],
      dimple: "#0d3820",
    },
  };

  /* 动态读取当日日期，确保印面与单号永远与当天同步 */
  const now = new Date();
  const yyyy = String(now.getFullYear());
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  const DATE_SHORT = `${mm} · ${dd}`;
  const DATE_FULL = `${yyyy} · ${mm} · ${dd}`;
  if (slipNo) {
    slipNo.textContent = `No. ${mm}${dd}`;
  }

  let activeInkKey = "cobalt";
  let inkLevel = 1;
  let faceIndex = 0;
  let lockedFace = null; // 点印泥盒盖子时可固定或轮换印面
  let lidRotDeg = -14;
  let hintResetTimer = null;
  let svgIdCounter = 0;
  const pendingTimers = new Set();
  const actionQueue = [];
  let isActing = false;
  let currentSealCenter = null;

  /* ---------- 印面：均为静态 SVG 模板（修正成功大圆章环形字距零重叠） ---------- */

  function nextSvgId() {
    svgIdCounter += 1;
    return `folio-arc-${svgIdCounter}`;
  }

  const FACES = {
    round() {
      const arcId = nextSvgId();
      return `
        <svg viewBox="0 0 72 72" width="70" height="70">
          <g filter="url(#ink-rough-a)" fill="none" stroke="currentColor">
            <circle cx="36" cy="36" r="32" stroke-width="2.6" />
            <circle cx="36" cy="36" r="27.5" stroke-width="0.8" />
            <path id="${arcId}" d="M12 36a24 24 0 0 1 48 0" stroke="none" />
            <text font-size="7.2" letter-spacing="1.6" fill="currentColor" stroke="none">
              <textPath href="#${arcId}" startOffset="50%" text-anchor="middle">DOCUCHECK</textPath>
            </text>
            <text x="36" y="42.5" font-size="17" text-anchor="middle" fill="currentColor" stroke="none">已核</text>
            <text x="36" y="55" font-size="6.4" letter-spacing="0.8" text-anchor="middle" fill="currentColor" stroke="none">${DATE_SHORT}</text>
          </g>
        </svg>`;
    },
    rect() {
      return `
        <svg viewBox="0 0 100 40" width="100" height="40">
          <g filter="url(#ink-rough-b)" fill="none" stroke="currentColor">
            <rect x="1.5" y="1.5" width="97" height="37" rx="3" stroke-width="2.4" />
            <rect x="5" y="5" width="90" height="30" rx="1.5" stroke-width="0.7" />
            <text x="50" y="25.5" font-size="15" letter-spacing="3" text-anchor="middle" fill="currentColor" stroke="none">原文已对</text>
          </g>
        </svg>`;
    },
    square() {
      return `
        <svg viewBox="0 0 54 54" width="54" height="54">
          <g filter="url(#ink-rough-a)">
            <rect x="1" y="1" width="52" height="52" rx="3" fill="currentColor" />
            <g fill="#fcfbf8" font-size="18" text-anchor="middle">
              <text x="39" y="24">审</text>
              <text x="39" y="45">核</text>
              <text x="15" y="24">无</text>
              <text x="15" y="45">误</text>
            </g>
          </g>
        </svg>`;
    },
    seam() {
      // 上半弧 + 下半弧对称排版，彻底避免整圆首尾文字在 12 点位重叠
      const topArcId = nextSvgId();
      const botArcId = nextSvgId();
      return `
        <svg viewBox="0 0 104 104" width="104" height="104">
          <g filter="url(#ink-rough-b)" fill="none" stroke="currentColor">
            <circle cx="52" cy="52" r="48" stroke-width="2.9" />
            <circle cx="52" cy="52" r="43.5" stroke-width="0.85" />
            <path id="${topArcId}" d="M16.5 52a35.5 35.5 0 0 1 71 0" stroke="none" />
            <path id="${botArcId}" d="M12.5 52a39.5 39.5 0 0 0 79 0" stroke="none" />
            <text font-size="6.8" letter-spacing="1.8" fill="currentColor" stroke="none">
              <textPath href="#${topArcId}" startOffset="50%" text-anchor="middle">DOCUCHECK · 采购核验</textPath>
            </text>
            <text font-size="6.6" letter-spacing="2.2" fill="currentColor" stroke="none">
              <textPath href="#${botArcId}" startOffset="50%" text-anchor="middle">原件可溯 · 审单留痕</textPath>
            </text>
            <circle cx="52" cy="52" r="29.5" stroke-width="0.7" />
            <path d="M45.5 39.5l4.5 4.2l9.5-9.8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
            <text x="52" y="58.5" font-size="12.5" letter-spacing="0.6" text-anchor="middle" fill="currentColor" stroke="none">核验通过</text>
            <text x="52" y="68.5" font-size="5.8" letter-spacing="0.6" text-anchor="middle" fill="currentColor" stroke="none">${DATE_FULL}</text>
          </g>
        </svg>`;
    },
  };

  const FREE_FACE_ORDER = ["round", "rect", "square"];

  /* ---------- 基础工具与安全区判定 ---------- */

  function isReducedMotion() {
    return motionQuery.matches;
  }

  function isDeskActive() {
    return deskQuery.matches;
  }

  function schedule(callback, delayMs) {
    const id = window.setTimeout(() => {
      pendingTimers.delete(id);
      callback();
    }, delayMs);
    pendingTimers.add(id);
  }

  function cancelScheduled() {
    for (const timerId of pendingTimers) {
      window.clearTimeout(timerId);
    }
    pendingTimers.clear();
  }

  function centerOf(element) {
    const rect = element.getBoundingClientRect();
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
  }

  function moveSealTo(point, durationMs = FLY_MS, easing = "cubic-bezier(0.42, 0, 0.18, 1)") {
    seal.style.setProperty("--seal-fly", `${durationMs}ms`);
    seal.style.setProperty("--seal-ease", easing);
    seal.style.setProperty("--x", `${Math.round(point.x - SEAL_SIZE / 2)}px`);
    seal.style.setProperty("--y", `${Math.round(point.y - SEAL_SIZE / 2)}px`);
    currentSealCenter = { x: point.x, y: point.y };
  }

  function parkSeal(durationMs = FLY_MS, easing = "cubic-bezier(0.42, 0, 0.18, 1)") {
    moveSealTo(centerOf(sealHome), durationMs, easing);
  }

  function restartAnimation(element, attribute) {
    element.removeAttribute(attribute);
    void element.offsetWidth;
    element.setAttribute(attribute, "true");
  }

  /* 判断某点是否在可自由盖章的空白暖纸内（为表单留 52px/40px 缓冲，排除静物与核验单） */
  function isFreeStampPoint(x, y, target) {
    if (!isDeskActive()) return false;
    if (
      target &&
      target.closest(
        ".login-column, #slip-stack, .still-life, #color-bar, #clear-bar"
      )
    ) {
      return false;
    }

    const col = document.querySelector(".login-column");
    if (col) {
      const r = col.getBoundingClientRect();
      if (x >= r.left - 52 && x <= r.right + 52 && y >= r.top - 40 && y <= r.bottom + 34) {
        return false;
      }
    }

    // 留出页面外缘 44px，避免印章截断在边框外
    if (x < 48 || x > window.innerWidth - 48 || y < 48 || y > window.innerHeight - 48) {
      return false;
    }
    return true;
  }

  /* 判断两点连线是否会横穿中央登录按钮与反馈区；如会，则构造一个低位弧线过点绕行 */
  function getAvoidFormWaypoint(from, to) {
    const col = document.querySelector(".login-column");
    if (!col || !from || !to) return null;
    const r = col.getBoundingClientRect();
    const crossesHorizontally =
      (from.x < r.left && to.x > r.right) || (from.x > r.right && to.x < r.left);
    if (!crossesHorizontally) return null;

    const midY = (from.y + to.y) / 2;
    const safeBottomY = Math.min(window.innerHeight - 62, r.bottom + 42);
    if (midY >= r.top - 20 && midY <= safeBottomY - 12) {
      return { x: (from.x + to.x) / 2, y: safeBottomY };
    }
    return null;
  }

  /* ---------- 队列式印章调度（连点不吞印、不白耗墨、回程绕行表单下方） ---------- */

  function enqueueAction(action) {
    actionQueue.push(action);
    if (!isActing) runNextAction();
  }

  function runNextAction() {
    if (actionQueue.length === 0) return;
    // Check ink when a queued click reaches the front. Several clicks may
    // have been accepted before the stamp used up the previous dip.
    if (actionQueue[0].needsInk && inkLevel <= 0.05) {
      actionQueue.unshift(createDipAction());
    }
    const action = actionQueue.shift();
    isActing = true;
    folio.dataset.deskActive = "stamp";

    const target = typeof action.target === "function" ? action.target() : action.target;
    const holdMs = action.holdMs ?? 100;

    if (isReducedMotion() || !isDeskActive()) {
      action.onPress(target);
      seal.dataset.phase = "rest";
      parkSeal(0);
      isActing = false;
      folio.dataset.deskActive = "idle";
      if (actionQueue.length > 0) runNextAction();
      return;
    }

    const flyMs = action.chained ? CHAIN_FLY_MS : FLY_MS;
    const waypoint = getAvoidFormWaypoint(currentSealCenter || centerOf(sealHome), target);

    seal.dataset.phase = "lift";

    const arriveAt = waypoint ? Math.round(flyMs * 0.52) + Math.round(flyMs * 0.56) : flyMs;

    if (waypoint) {
      const leg1 = Math.round(flyMs * 0.52);
      const leg2 = Math.round(flyMs * 0.56);
      moveSealTo(waypoint, leg1, "cubic-bezier(0.32, 0, 0.72, 0.9)");
      schedule(() => {
        moveSealTo(target, leg2, "cubic-bezier(0.18, 0.2, 0.2, 1)");
      }, leg1);
    } else {
      moveSealTo(target, flyMs);
    }

    const pressAt = arriveAt;
    const imprintAt = pressAt + PRESS_IN_MS;
    const liftAt = imprintAt + holdMs;
    const nextAt = liftAt + LIFT_MS;

    schedule(() => {
      seal.dataset.phase = "press";
    }, pressAt);

    schedule(() => {
      action.onPress(target);
    }, imprintAt);

    schedule(() => {
      seal.dataset.phase = "lift";
    }, liftAt);

    schedule(() => {
      // 如果队列里还有下一个点击，直接飞向下一个落点（不先飞回停放位，连点超丝滑！）
      if (actionQueue.length > 0) {
        actionQueue[0].chained = true;
        runNextAction();
        return;
      }

      // 队列空了，优雅回位（如从右侧核验单返回，则绕行表单下方避免横穿按钮与提示）
      const home = centerOf(sealHome);
      const retWaypoint = getAvoidFormWaypoint(currentSealCenter, home);

      if (retWaypoint) {
        const rLeg1 = 230;
        const rLeg2 = 260;
        moveSealTo(retWaypoint, rLeg1, "cubic-bezier(0.35, 0, 0.75, 0.9)");
        schedule(() => {
          parkSeal(rLeg2, "cubic-bezier(0.18, 0.25, 0.2, 1)");
        }, rLeg1);
        schedule(() => {
          seal.dataset.phase = "rest";
          isActing = false;
          folio.dataset.deskActive = "idle";
          if (actionQueue.length > 0) runNextAction();
        }, rLeg1 + rLeg2 + 20);
      } else {
        const retMs = 360;
        parkSeal(retMs);
        schedule(() => {
          seal.dataset.phase = "rest";
          isActing = false;
          folio.dataset.deskActive = "idle";
          if (actionQueue.length > 0) runNextAction();
        }, retMs + 20);
      }
    }, nextAt);
  }

  /* ---------- 印迹创建与颜色切换 ---------- */

  function syncClearBarState() {
    if (!clearBar) return;
    const count =
      imprintLayer.querySelectorAll(".imprint:not([data-fading])").length +
      slipSealSlot.querySelectorAll(".imprint:not([data-fading])").length;
    clearBar.dataset.hasStamps = count > 0 ? "true" : "false";
    if (clearBarLabel) {
      clearBarLabel.textContent = count > 0 ? `清空印章 (${count})` : "清空印章";
    }
  }

  function stopActions() {
    actionQueue.length = 0;
    cancelScheduled();
    isActing = false;
    seal.dataset.phase = "rest";
    folio.dataset.deskActive = "idle";
    parkWithoutAnimation();
  }

  function clearAllImprints() {
    stopActions();
    for (const imprint of imprintLayer.querySelectorAll(".imprint")) {
      fadeOutAndRemove(imprint);
    }
    clearSlipSeal();
    inkLevel = 1;
    updateHint();
    syncClearBarState();
  }

  function addImprint(container, point, faceName, inkOpacity, rotationDeg, colorHex) {
    const imprint = document.createElement("div");
    imprint.className = "imprint";
    imprint.dataset.face = faceName;
    if (point) {
      imprint.style.left = `${Math.round(point.x)}px`;
      imprint.style.top = `${Math.round(point.y)}px`;
    }
    imprint.style.setProperty("--ink", inkOpacity.toFixed(2));
    imprint.style.setProperty("--rot", `${rotationDeg.toFixed(1)}deg`);
    imprint.style.setProperty("--imprint-color", colorHex || INK_PALETTES[activeInkKey].color);
    imprint.innerHTML = FACES[faceName]();
    container.appendChild(imprint);
    syncClearBarState();
    return imprint;
  }

  function fadeOutAndRemove(imprint) {
    if (imprint.dataset.fading) return;
    imprint.dataset.fading = "true";
    syncClearBarState();
    if (isReducedMotion()) {
      imprint.remove();
    } else {
      window.setTimeout(() => imprint.remove(), 560);
    }
  }

  function trimFreeImprints() {
    const freeImprints = imprintLayer.querySelectorAll(".imprint:not([data-fading])");
    const overflow = freeImprints.length - MAX_FREE_IMPRINTS;
    for (let index = 0; index < overflow; index += 1) {
      fadeOutAndRemove(freeImprints[index]);
    }
  }

  function updateHint() {
    if (hintResetTimer) {
      window.clearTimeout(hintResetTimer);
      hintResetTimer = null;
    }
    const isLow = inkLevel < 0.5;
    hint.textContent = isLow ? HINT_LOW_INK : HINT_DEFAULT;
    hint.dataset.tone = isLow ? "low" : "default";
    inkPad.dataset.low = isLow ? "true" : "false";
  }

  function flashHint(text) {
    if (hintResetTimer) window.clearTimeout(hintResetTimer);
    hint.textContent = text;
    hint.dataset.tone = "default";
    hintResetTimer = window.setTimeout(() => {
      hintResetTimer = null;
      updateHint();
    }, 1600);
  }

  /* 点击青花印泥盒盖子：轻旋盒盖并切换印面（零额外工具栏负担） */
  function cycleStampFaceFromLid() {
    lidRotDeg += 34;
    if (inkLidBtn) {
      inkLidBtn.style.setProperty("--lid-rot", `${lidRotDeg}deg`);
    }
    const order = [null, ...FREE_FACE_ORDER];
    const nextIdx = (order.indexOf(lockedFace) + 1) % order.length;
    lockedFace = order[nextIdx];
    flashHint(lockedFace ? `印面：${FACE_LABELS[lockedFace]}` : "印面：自动轮换");
  }

  function switchInkColor(key) {
    const pal = INK_PALETTES[key];
    if (!pal) return;
    activeInkKey = key;
    folio.style.setProperty("--active-ink", pal.color);

    inkStop0.setAttribute("stop-color", pal.stops[0]);
    inkStop1.setAttribute("stop-color", pal.stops[1]);
    inkStop2.setAttribute("stop-color", pal.stops[2]);
    inkDimple.setAttribute("stroke", pal.dimple);
    inkLidBadge.setAttribute("fill", pal.color);
    sealTopDot.setAttribute("fill", pal.color);
    colorBarLabel.textContent = pal.name;

    colorSwatches.forEach((btn) => {
      btn.dataset.active = btn.dataset.inkColor === key ? "true" : "false";
    });

    enqueueAction(createDipAction());
  }

  /* ---------- 自由盖章、蘸墨与核验单局部骑缝章 ---------- */

  function stampAt(point) {
    enqueueAction({
      target: point,
      needsInk: true,
      holdMs: 95,
      onPress(pos) {
        // 真正落印瞬间才扣墨水与推进印面，彻底杜绝吞印白耗墨
        const faceName = lockedFace || FREE_FACE_ORDER[faceIndex % FREE_FACE_ORDER.length];
        if (!lockedFace) faceIndex += 1;
        // 自由印迹保持轻盈纸墨透感，不抢中央 DocuCheck 表单视线
        const inkOpacity = 0.16 + 0.62 * inkLevel;
        inkLevel = Math.max(0, inkLevel - INK_STEP);
        const rotationDeg = Math.random() * 22 - 11;

        addImprint(
          imprintLayer,
          pos,
          faceName,
          inkOpacity,
          rotationDeg,
          INK_PALETTES[activeInkKey].color
        );
        trimFreeImprints();
        updateHint();
      },
    });
  }

  function createDipAction() {
    return {
      target: () => centerOf(inkPad),
      holdMs: 180,
      onPress() {
        inkLevel = 1;
        if (!isReducedMotion()) restartAnimation(inkPad, "data-dipped");
        updateHint();
      },
    };
  }

  function clearSlipSeal() {
    for (const el of slipSealSlot.querySelectorAll(".imprint")) {
      fadeOutAndRemove(el);
    }
    slipSpot.dataset.stamped = "false";
  }

  function stampSlipSeal() {
    enqueueAction({
      target: () => centerOf(slipSpot),
      holdMs: 190,
      onPress() {
        clearSlipSeal();
        const rot = -8 + Math.random() * 6;
        addImprint(slipSealSlot, null, "seam", 0.92, rot);
        slipSpot.dataset.stamped = "true";
      },
    });
  }

  /* 动态切换光标：表单保护区与静物上恢复默认指针，空白纸面显示盖章准星 */
  desk.addEventListener("pointermove", (event) => {
    if (!isDeskActive()) return;
    const stampable = isFreeStampPoint(event.clientX, event.clientY, event.target);
    const val = stampable ? "true" : "false";
    if (desk.dataset.stampable !== val) {
      desk.dataset.stampable = val;
    }
  });

  desk.addEventListener("click", (event) => {
    if (!isDeskActive()) return;

    if (event.target.closest("#clear-all-stamps")) {
      clearAllImprints();
      return;
    }

    const swatch = event.target.closest(".color-swatch");
    if (swatch) {
      switchInkColor(swatch.dataset.inkColor);
      return;
    }

    if (event.target.closest("#ink-lid")) {
      cycleStampFaceFromLid();
      return;
    }

    if (event.target.closest("#ink-pad")) {
      enqueueAction(createDipAction());
      return;
    }

    if (event.target.closest("#review-row")) {
      const done = reviewRow.dataset.done === "true";
      reviewRow.dataset.done = done ? "false" : "true";
      reviewVal.textContent = done ? "保留人工复核" : "已人工复核";
      slipQuote.dataset.open = done ? "false" : "true";
      return;
    }

    if (event.target.closest("#slip-spot")) {
      stampSlipSeal();
      return;
    }

    if (!isFreeStampPoint(event.clientX, event.clientY, event.target)) {
      return;
    }

    stampAt({ x: event.clientX, y: event.clientY });
  });

  /* ---------- 核验单、手写签名与表单状态联动 ---------- */

  function syncSlipRows() {
    const rawUsername = (usernameInput?.value ?? document.getElementById("kc-attempted-username")?.value ?? "").trim();
    const hasUsername = rawUsername.length > 0;
    const hasPassword = passwordInput.value.length > 0;
    const isPasswordVisible = passwordInput.type === "text";

    usernameRow.dataset.done = hasUsername ? "true" : "false";
    usernameRow.querySelector(".slip-val").textContent = hasUsername ? "已填写" : "待填写";

    // 将账号名同步手写签入核验单底部「核验人」横线
    slipSignature.textContent = rawUsername;
    slipSignature.dataset.filled = hasUsername ? "true" : "false";

    passwordRow.dataset.done = hasPassword ? "true" : "false";
    passwordRow.dataset.reveal = hasPassword && isPasswordVisible ? "true" : "false";
    let passwordText = "待填写";
    if (hasPassword) {
      passwordText = isPasswordVisible ? "明文核对中" : "已填写";
    }
    passwordRow.querySelector(".slip-val").textContent = passwordText;
  }

  function syncSlipFlags() {
    const usernameInvalid = usernameField?.dataset.invalid === "true";
    const passwordInvalid = passwordField.dataset.invalid === "true";
    usernameRow.dataset.flag = usernameInvalid ? "true" : "false";
    passwordRow.dataset.flag = passwordInvalid ? "true" : "false";

    if (slip.dataset.state === "error" && !usernameInvalid && !passwordInvalid) {
      slip.dataset.state = "idle";
    }
  }

  form.addEventListener("input", () => {
    syncSlipRows();
    syncSlipFlags();
    folio.dataset.slipAwake = String(slip.dataset.state === "error");
  });
  form.addEventListener("change", syncSlipRows);
  document.getElementById("toggle-password").addEventListener("click", syncSlipRows);

  /* 悬停印泥盒或盖章处时，静止木章微抬蓄势，带来细腻的“器具响应感” */
  function bindSealAnticipation(el) {
    if (!el) return;
    el.addEventListener("pointerenter", () => {
      if (!isActing && seal.dataset.phase === "rest" && !isReducedMotion()) {
        seal.dataset.phase = "ready";
      }
    });
    el.addEventListener("pointerleave", () => {
      if (!isActing && seal.dataset.phase === "ready") {
        seal.dataset.phase = "rest";
      }
    });
  }
  bindSealAnticipation(inkLidBtn);
  bindSealAnticipation(inkPad);
  bindSealAnticipation(slipSpot);

  /* 零噪音可发现性微提示：悬停盒盖或四色条时轻提示玩法，移开恢复 */
  if (inkLidBtn) {
    inkLidBtn.addEventListener("pointerenter", () => {
      if (!hintResetTimer) {
        hint.textContent = "点击盒盖切换印面";
        hint.dataset.tone = "default";
      }
    });
    inkLidBtn.addEventListener("pointerleave", () => {
      if (!hintResetTimer) updateHint();
    });
  }

  if (colorBar) {
    colorBar.addEventListener("pointerenter", () => {
      colorBarLabel.textContent = `${INK_PALETTES[activeInkKey].name} · 点击换墨`;
    });
    colorBar.addEventListener("pointerleave", () => {
      colorBarLabel.textContent = INK_PALETTES[activeInkKey].name;
    });
  }

  function syncFormFocusState() {
    window.setTimeout(() => {
      const a = document.activeElement;
      const focused = a === usernameInput || a === passwordInput;
      folio.dataset.formFocus = focused ? "true" : "false";
    }, 15);
  }

  usernameInput?.addEventListener("focus", () => {
    usernameRow.dataset.active = "true";
    folio.dataset.formFocus = "true";
  });
  usernameInput?.addEventListener("blur", () => {
    usernameRow.dataset.active = "false";
    syncFormFocusState();
  });
  passwordInput.addEventListener("focus", () => {
    passwordRow.dataset.active = "true";
    folio.dataset.formFocus = "true";
  });
  passwordInput.addEventListener("blur", () => {
    passwordRow.dataset.active = "false";
    syncFormFocusState();
  });

  function syncFormState() {
    const state = submit.dataset.state === "loading" ? "loading" :
      feedback.dataset.tone === "error" ? "error" : "idle";
    syncSlipRows();
    slip.dataset.state = state;
    folio.dataset.slipAwake = String(state !== "idle");
    syncSlipFlags();

    if (state === "error" && isDeskActive() && !isReducedMotion()) {
      restartAnimation(slip, "data-shake");
    }
  }

  form.addEventListener("folio:form-state", syncFormState);
  window.addEventListener("pageshow", syncSlipRows);

  /* ---------- 初始停放与尺寸变化 ---------- */

  function parkWithoutAnimation() {
    parkSeal(0);
    seal.dataset.animate = "true";
  }

  window.addEventListener("resize", () => {
    if (!isActing && (seal.dataset.phase === "rest" || seal.dataset.phase === "ready")) {
      cancelScheduled();
      parkWithoutAnimation();
    }
  });
  deskQuery.addEventListener("change", stopActions);

  parkWithoutAnimation();
  syncFormState();
  updateHint();
})();
