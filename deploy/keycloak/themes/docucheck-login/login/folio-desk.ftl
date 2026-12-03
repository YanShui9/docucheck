<div class="desk" id="desk" data-stampable="true" role="presentation">
    <div class="desk-sheet" aria-hidden="true">
      <div class="desk-pattern"></div>
      <div class="desk-margin-ticks" aria-hidden="true">
        <span>01</span><span>05</span><span>10</span><span>15</span><span>20</span>
      </div>
      <div class="desk-center-veil"></div>
      <div class="desk-slip-veil"></div>
    </div>

    <div class="desk-frame">
      <span class="crop crop--tl" aria-hidden="true"></span>
      <span class="crop crop--tr" aria-hidden="true"></span>
      <span class="crop crop--bl" aria-hidden="true"></span>
      <span class="crop crop--br" aria-hidden="true"></span>
      <svg class="register-mark" viewBox="0 0 22 22" width="22" height="22" aria-hidden="true">
        <circle cx="11" cy="11" r="5.5" fill="none" stroke="currentColor" stroke-width="0.9" />
        <path d="M11 1v20M1 11h20" stroke="currentColor" stroke-width="0.9" />
      </svg>

      <div class="color-bar" id="color-bar" role="presentation" title="切换印泥颜色">
        <button type="button" class="color-swatch" data-ink-color="cobalt" data-active="true" tabindex="-1" title="钴蓝印泥"></button>
        <button type="button" class="color-swatch" data-ink-color="teal" data-active="false" tabindex="-1" title="青黛印泥"></button>
        <button type="button" class="color-swatch" data-ink-color="ochre" data-active="false" tabindex="-1" title="暖赭印泥"></button>
        <button type="button" class="color-swatch" data-ink-color="pine" data-active="false" tabindex="-1" title="松绿印泥"></button>
        <span class="color-bar-label" id="color-bar-label">钴蓝</span>
      </div>
    </div>

    <div class="clear-bar" id="clear-bar" data-has-stamps="false" role="presentation">
      <button type="button" class="clear-bar-btn" id="clear-all-stamps" tabindex="-1" title="清除纸面与核验单上的全部印章">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M3 13h10M4.8 9.8l5.3-5.3a1.25 1.25 0 0 1 1.77 0l1.08 1.08a1.25 1.25 0 0 1 0 1.77L7.65 12.65H4.8V9.8Z" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <span id="clear-bar-label">清空印章</span>
      </button>
    </div>

    <div class="desk-art">
      <div class="still-life">
        <button type="button" class="ink-lid-btn" id="ink-lid" tabindex="-1" title="点击印泥盒盖子切换印面（已核 / 原文已对 / 审核无误）">
          <svg class="ink-lid" viewBox="0 0 120 120" width="92" height="92" aria-hidden="true">
            <circle cx="60" cy="60" r="56" fill="#fdfcf8" stroke="#dcd6c8" stroke-width="1" />
            <circle cx="60" cy="60" r="50" fill="none" stroke="#186b86" stroke-opacity="0.55" stroke-width="0.9" />
            <circle cx="60" cy="60" r="47" fill="none" stroke="#186b86" stroke-opacity="0.3" stroke-width="0.6" />
            <g fill="none" stroke="#186b86" stroke-opacity="0.5" stroke-width="0.9" stroke-linecap="round">
              <path d="M60 22c6 6 6 12 0 16c-6-4-6-10 0-16Z" />
              <path d="M98 60c-6 6-12 6-16 0c4-6 10-6 16 0Z" />
              <path d="M60 98c-6-6-6-12 0-16c6 4 6 10 0 16Z" />
              <path d="M22 60c6-6 12-6 16 0c-4 6-10 6-16 0Z" />
            </g>
            <rect id="ink-lid-badge" x="49" y="49" width="22" height="22" rx="2" fill="#1d4696" fill-opacity="0.88" />
            <text x="60" y="65.5" text-anchor="middle" class="ink-lid-glyph">核</text>
          </svg>
        </button>

        <button type="button" class="ink-pad" id="ink-pad" data-low="false" tabindex="-1" title="点击印泥盒蘸墨">
          <svg viewBox="0 0 120 120" width="106" height="106" aria-hidden="true">
            <defs>
              <radialGradient id="ink-surface" cx="42%" cy="38%" r="70%">
                <stop id="ink-stop-0" offset="0" stop-color="#2d5bb4" />
                <stop id="ink-stop-1" offset="0.65" stop-color="#1d4696" />
                <stop id="ink-stop-2" offset="1" stop-color="#132f69" />
              </radialGradient>
            </defs>
            <circle cx="60" cy="60" r="56" fill="#fdfcf8" stroke="#d6cfbf" stroke-width="1" />
            <circle cx="60" cy="60" r="51.5" fill="none" stroke="#186b86" stroke-opacity="0.5" stroke-width="0.8" />
            <circle cx="60" cy="60" r="44" fill="url(#ink-surface)" />
            <circle cx="60" cy="60" r="44" fill="#000" fill-opacity="0.18" filter="url(#ink-grain)" />
            <ellipse cx="46" cy="42" rx="16" ry="9" fill="#fff" fill-opacity="0.09" transform="rotate(-28 46 42)" />
            <circle class="ink-dimple" id="ink-dimple" cx="60" cy="60" r="24" fill="none" stroke="#0e2554" stroke-width="5" />
          </svg>
        </button>

        <span class="seal-home" id="seal-home" aria-hidden="true"></span>
        <p class="desk-hint" id="desk-hint" data-tone="default">轻点纸面盖章</p>
      </div>

      <div class="slip-stack" id="slip-stack">
        <div class="slip slip--under" aria-hidden="true">
          <span class="slip-under-peek">A4+B4 · 含税 ¥4,680</span>
        </div>
        <div class="slip slip--main" id="slip" data-state="idle">
          <span class="slip-tape" aria-hidden="true"></span>
          <div class="slip-head">
            <span class="slip-title">采购核验单</span>
            <span class="slip-no" id="slip-no">No. 1124</span>
          </div>
          <p class="slip-sub">办公设备采购 · 第 2 包</p>

          <ol class="slip-rows">
            <li class="slip-row" data-row="username" data-done="false">
              <span class="slip-box" aria-hidden="true">
                <svg class="slip-check" viewBox="0 0 18 18" width="18" height="18"><path d="M3.2 9.4l3.6 3.4L15.8 2.2" pathLength="100" /></svg>
              </span>
              <span class="slip-key">经办账号</span>
              <span class="slip-val">待填写</span>
              <svg class="slip-circle" viewBox="0 0 240 44" preserveAspectRatio="none" aria-hidden="true"><path d="M20 31C9 20 58 6 122 6c66 0 112 6 110 18c-2 12-60 16-118 15C54 38 6 33 10 22c3-8 24-13 44-14" pathLength="100" vector-effect="non-scaling-stroke" /></svg>
            </li>
            <li class="slip-row" data-row="password" data-done="false">
              <span class="slip-box" aria-hidden="true">
                <svg class="slip-check" viewBox="0 0 18 18" width="18" height="18"><path d="M3.2 9.4l3.6 3.4L15.8 2.2" pathLength="100" /></svg>
              </span>
              <span class="slip-key">登录口令</span>
              <span class="slip-val">待填写</span>
              <svg class="slip-circle" viewBox="0 0 240 44" preserveAspectRatio="none" aria-hidden="true"><path d="M16 28C10 17 62 7 126 7c62 0 110 5 107 17c-3 11-56 15-116 14C58 37 8 34 11 23c2-8 22-12 42-13" pathLength="100" vector-effect="non-scaling-stroke" /></svg>
            </li>
            <li class="slip-row" data-row="source" data-done="true" data-tone="teal">
              <span class="slip-box" aria-hidden="true">
                <svg class="slip-check" viewBox="0 0 18 18" width="18" height="18"><path d="M3.2 9.4l3.6 3.4L15.8 2.2" pathLength="100" /></svg>
              </span>
              <span class="slip-key">原文依据</span>
              <span class="slip-val">Sheet1 · B4</span>
            </li>
            <li class="slip-row slip-row--interactive" id="review-row" data-row="review" data-done="false" data-tone="warm" title="点击试做一次人工复核确认">
              <span class="slip-box slip-box--query" aria-hidden="true">
                <span class="slip-query-glyph">?</span>
                <svg class="slip-check" viewBox="0 0 18 18" width="18" height="18"><path d="M3.2 9.4l3.6 3.4L15.8 2.2" pathLength="100" /></svg>
              </span>
              <span class="slip-key">交期口径</span>
              <span class="slip-val" id="review-val">保留人工复核</span>
            </li>
          </ol>

          <p class="slip-quote" id="slip-quote" data-open="false">附件 P.2：「15 日内交付」· 按工作日确认</p>
          <p class="slip-note">请重新核对</p>

          <div class="slip-foot">
            <span class="slip-sign">核验人</span>
            <span class="slip-line">
              <span class="slip-signature" id="slip-signature" data-filled="false"></span>
            </span>
          </div>

          <button type="button" class="slip-spot" id="slip-spot" tabindex="-1" title="点击此处在核验单边缘试盖骑缝章">
            <span class="slip-spot-label">盖章处</span>
            <span class="slip-seal-slot" id="slip-seal-slot"></span>
          </button>
          <span class="slip-ruler" aria-hidden="true"></span>
        </div>
      </div>
    </div>

    <div class="imprint-layer" id="imprint-layer" aria-hidden="true"></div>

    <svg class="desk-defs" width="0" height="0" focusable="false" aria-hidden="true">
      <filter id="ink-grain" x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7" />
        <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1.4 -0.55" />
        <feComposite in2="SourceGraphic" operator="in" />
      </filter>
      <filter id="ink-rough-a" x="-10%" y="-10%" width="120%" height="120%">
        <feTurbulence type="fractalNoise" baseFrequency="0.75" numOctaves="2" seed="3" result="noise" />
        <feColorMatrix in="noise" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -2.4 2.05" result="mask" />
        <feDisplacementMap in="SourceGraphic" in2="noise" scale="1.6" xChannelSelector="R" yChannelSelector="G" result="shifted" />
        <feComposite in="shifted" in2="mask" operator="in" />
      </filter>
      <filter id="ink-rough-b" x="-10%" y="-10%" width="120%" height="120%">
        <feTurbulence type="fractalNoise" baseFrequency="0.6" numOctaves="3" seed="11" result="noise" />
        <feColorMatrix in="noise" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -2.2 1.95" result="mask" />
        <feDisplacementMap in="SourceGraphic" in2="noise" scale="2" xChannelSelector="G" yChannelSelector="R" result="shifted" />
        <feComposite in="shifted" in2="mask" operator="in" />
      </filter>
    </svg>
  </div>

  <div class="seal" id="seal" data-phase="rest" data-animate="false" aria-hidden="true">
    <span class="seal-shadow"></span>
    <svg class="seal-body" viewBox="0 0 72 72" width="64" height="64">
      <defs>
        <radialGradient id="seal-wood" cx="36%" cy="30%" r="78%">
          <stop offset="0" stop-color="#fbf6ea" />
          <stop offset="0.55" stop-color="#ebe0ca" />
          <stop offset="1" stop-color="#d3c3a4" />
        </radialGradient>
        <radialGradient id="seal-knob" cx="38%" cy="32%" r="72%">
          <stop offset="0" stop-color="#fffdf7" />
          <stop offset="1" stop-color="#ddd0b6" />
        </radialGradient>
      </defs>
      <circle cx="36" cy="36" r="31" fill="url(#seal-wood)" stroke="#c4b291" stroke-width="0.8" />
      <circle cx="36" cy="36" r="25" fill="none" stroke="#8a7350" stroke-opacity="0.18" stroke-width="0.8" />
      <circle cx="36" cy="36" r="13.5" fill="url(#seal-knob)" stroke="#8a7350" stroke-opacity="0.25" stroke-width="0.8" />
      <circle id="seal-top-dot" cx="36" cy="9.6" r="2.2" fill="#1d4696" />
    </svg>
  </div>
