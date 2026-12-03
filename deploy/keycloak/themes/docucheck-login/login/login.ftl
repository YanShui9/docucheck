<#import "template.ftl" as layout>
<#import "social-providers.ftl" as identityProviders>
<#import "passkeys.ftl" as passkeys>

<#assign showRegistration = realm.password && realm.registrationAllowed && !registrationDisabled??>
<@layout.registrationLayout displayMessage=!realm.password displayInfo=showRegistration; section>
  <#if section == "header">
    登录工作台
  <#elseif section == "form" && realm.password>
    <#assign feedback = messagesPerField.getFirstError("username", "password")>
    <#assign tone = "empty">
    <#if feedback?has_content>
      <#assign tone = "error">
    <#elseif message?has_content && (message.type != "warning" || !isAppInitiatedAction??)>
      <#assign feedback = message.summary tone = message.type>
    </#if>
    <#assign invalid = (tone == "error")?c>
    <link rel="stylesheet" href="${url.resourcesPath}/fonts/lxgwwenkaigbscreen.css">
    <link rel="stylesheet" href="${url.resourcesPath}/css/folio.css">
    <link rel="stylesheet" href="${url.resourcesPath}/css/folio-desk.css">
    <div class="folio">
      <div class="login-shell">
        <div class="login-stage">
          <section class="login-column" aria-labelledby="login-heading">
            <header class="login-header">
              <div class="brand-mark brand-mark--hero" aria-label="DocuCheck">
                <span class="brand-emblem" aria-hidden="true">
                  <svg class="brand-icon" viewBox="0 0 24 24" width="22" height="22" fill="none">
                    <path d="M6 3.5h8.2l4.3 4.3V19.5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1Z" stroke="currentColor" stroke-width="1.65" stroke-linejoin="round" />
                    <path d="M14 3.7v3.8a.7.7 0 0 0 .7.7h3.6" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" />
                    <path class="brand-check" d="M8.8 14.1l2.3 2.2 4.6-4.8" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" />
                  </svg>
                </span>
                <span class="brand-name">DocuCheck</span>
              </div>
              <h1 id="login-heading" class="login-title">登录工作台</h1>
              <p class="login-subtitle">核对采购要求、供应商报价和原文依据。</p>
            </header>
            <form id="kc-form-login" class="login-form" action="${url.loginAction}" method="post" novalidate>
              <#if !usernameHidden??>
                <div class="field" data-field="username" data-invalid="${invalid}">
                  <label class="field-label" for="username">账号</label>
                  <input id="username" name="username" type="text" class="field-input"
                         value="${login.username!''}" placeholder="请输入账号" autocomplete="${(enableWebAuthnConditionalUI?has_content)?then('username webauthn', 'username')}"
                         spellcheck="false" autocapitalize="none" aria-invalid="${invalid}"<#if tone == "error"> aria-describedby="form-feedback"</#if>>
                </div>
              </#if>
              <div class="field" data-field="password" data-invalid="${invalid}">
                <label class="field-label" for="password">密码</label>
                <div class="input-group">
                  <input id="password" name="password" type="password" class="input-group-control"
                         placeholder="请输入密码" autocomplete="current-password" spellcheck="false"
                         aria-invalid="${invalid}"<#if tone == "error"> aria-describedby="form-feedback"</#if>>
                  <div class="input-group-addon">
                    <button id="toggle-password" type="button" class="password-toggle" aria-controls="password" aria-pressed="false">显示<span class="sr-only">密码</span></button>
                  </div>
                </div>
              </div>
              <input type="hidden" id="id-hidden-input" name="credentialId"<#if auth.selectedCredential?has_content> value="${auth.selectedCredential}"</#if>>
              <div class="form-actions">
                <button id="kc-login" type="submit" name="login" class="submit-button" data-state="idle" aria-busy="false">
                  <span class="button-spinner" aria-hidden="true"></span>
                  <span class="button-label">登录</span>
                </button>
              </div>
              <div id="form-feedback" class="form-feedback" data-tone="${tone}" role="${(tone == 'error')?then('alert', 'status')}" aria-atomic="true">
                <#if feedback?has_content>
                  <div class="feedback-item">
                    <#if tone == "error">
                      <svg class="feedback-icon" viewBox="0 0 16 16" width="15" height="15" fill="none" aria-hidden="true">
                        <circle cx="8" cy="8" r="6.25" stroke="currentColor" stroke-width="1.3"/>
                        <path d="M8 4.85v3.6" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/>
                        <circle cx="8" cy="10.95" r=".85" fill="currentColor"/>
                      </svg>
                    </#if>
                    <span>${kcSanitize(feedback)?no_esc}</span>
                  </div>
                </#if>
              </div>
              <#if (realm.rememberMe && !usernameHidden??) || realm.resetPasswordAllowed>
                <div class="login-options">
                  <#if realm.rememberMe && !usernameHidden??>
                    <label><input id="rememberMe" name="rememberMe" type="checkbox"<#if login.rememberMe??> checked</#if>> ${msg("rememberMe")}</label>
                  </#if>
                  <#if realm.resetPasswordAllowed>
                    <a href="${url.loginResetCredentialsUrl}">${msg("doForgotPassword")}</a>
                  </#if>
                </div>
              </#if>
              <span id="password-visibility-status" class="sr-only" role="status"></span>
            </form>
            <@passkeys.conditionalUIData />
          </section>
        </div>
      </div>
      <#include "folio-desk.ftl">
    </div>
    <script src="${url.resourcesPath}/js/folio.js" defer></script>
    <script src="${url.resourcesPath}/js/folio-desk.js" defer></script>
  <#elseif section == "socialProviders">
    <#if realm.password && social.providers?has_content>
      <@identityProviders.show social=social/>
    </#if>
  <#elseif section == "info" && showRegistration>
    <div id="kc-registration-container">
      <div id="kc-registration">
        <span>${msg("noAccount")} <a href="${url.registrationUrl}">${msg("doRegister")}</a></span>
      </div>
    </div>
  </#if>
</@layout.registrationLayout>
