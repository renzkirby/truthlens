import { LEGAL_PREVIEW_ENABLED } from "../utils/legalPolicyPreview";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import LogoImage from "../assets/truthlens_logo.png";
import GlobalSearch from "./GlobalSearch.jsx";
import Icons from "./Icons.jsx";
import NotificationPopover from "./NotificationPopover.jsx";
import "./NavigationBar.css";
import Button from "./ui/Button.jsx";
import { useAuth } from "../hooks/useAuth";
import { useNotificationInbox } from "../hooks/useNotificationInbox";
import { useTheme } from "../hooks/useTheme";
import { canAccessWorkspace } from "../utils/workspace";
import {
   canAccessManagementConsole,
   canAccessPlatformSafetyConsole,
} from "../utils/management";

const ACCOUNT_PANEL_ID = "tl-app-nav-account-panel";

function NavigationBar() {
   const { user, logout } = useAuth();
   const { unreadCount } = useNotificationInbox();
   const { resolvedTheme, themePreference, toggleDarkMode } = useTheme();
   const [isOpen, setIsOpen] = useState(false);
   const [notificationsOpen, setNotificationsOpen] = useState(false);
   const dropdownRef = useRef(null);
   const accountTriggerRef = useRef(null);
   const explicitLogoutRef = useRef(false);
   const location = useLocation();
   const navigate = useNavigate();

   useEffect(() => () => {
      // BrowserRouter commits navigation in a transition. Clear auth only
      // after this protected surface has left the route tree.
      if (explicitLogoutRef.current) {
         explicitLogoutRef.current = false;
         logout();
      }
   }, [logout]);

   useEffect(() => {
      function handleClickOutside(e) {
         if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
            setIsOpen(false);
         }
      }
      document.addEventListener("mousedown", handleClickOutside);
      return () => document.removeEventListener("mousedown", handleClickOutside);
   }, []);

   useEffect(() => {
      if (!isOpen) return undefined;

      function handleAccountEscape(e) {
         if (e.key === "Escape") {
            setIsOpen(false);
            accountTriggerRef.current?.focus();
         }
      }

      document.addEventListener("keydown", handleAccountEscape);
      return () => document.removeEventListener("keydown", handleAccountEscape);
   }, [isOpen]);

   const closeNavigationOverlays = () => {
      setIsOpen(false);
      setNotificationsOpen(false);
   };
   const handleNotificationOpenChange = useCallback((nextOpen) => {
      setNotificationsOpen(nextOpen);
      if (nextOpen) setIsOpen(false);
   }, []);
   const canUseWorkspace = canAccessWorkspace(user);
   const canUseManagementConsole = canAccessManagementConsole(user);
   const canUsePlatformSafetyConsole = canAccessPlatformSafetyConsole(user);
   const managementDestination = canUseManagementConsole ? "/management" : "/management/safety";
   const canParticipateInCommunity = user?.community_identity?.can_participate !== false;
   const platformRole = user?.community_identity?.platform_role || null;
   const platformRoleLabel = user?.community_identity?.platform_role_label || null;
   const isPlatformStaff = user?.community_identity?.reputation_applicable === false;
   const reputationVisible = user?.community_identity?.reputation_visible !== false;
   const professionalIdentity = user?.community_identity?.professional_identity || null;
   const displayTrustScore = Number(user?.trust_breakdown?.trust_score ?? user?.trust_score ?? 0);
   const isCommunityRoute =
      location.pathname === "/community" ||
      location.pathname === "/thread/create" ||
      location.pathname.startsWith("/thread/detail/");
   const isVerifyRoute = location.pathname === "/verify" || location.pathname.startsWith("/analysis/");
   const isDashboardRoute = location.pathname === "/dashboard";
   const isWorkspaceRoute = location.pathname.startsWith("/workspace") || location.pathname === "/moderation";
   const isProfileRoute = location.pathname === "/profile";
   const isManagementRoute = location.pathname === "/management" || location.pathname.startsWith("/management/");
   const isSettingsRoute = location.pathname === "/settings";
   const isNotificationsRoute = location.pathname === "/notifications";
   return (
      <>
         <header className="top-navbar">
            <div className="tl-app-nav__start">
               <Link to="/community" className="tl-app-nav__brand">
                  <img src={LogoImage} alt="" className="tl-app-nav__brand-mark" />
                  <span className="tl-app-nav__brand-name">TruthLens</span>
               </Link>

               <nav className="tl-app-nav__primary" aria-label="Primary navigation">
                  <Link
                     to="/community"
                     className={`tl-app-nav__primary-link ${isCommunityRoute ? "active" : ""}`}
                     aria-current={isCommunityRoute ? "page" : undefined}
                  >
                     <Icons name="globe" />
                     Community
                  </Link>
                  <Link
                     to="/verify"
                     className={`tl-app-nav__primary-link ${isVerifyRoute ? "active" : ""}`}
                     aria-current={isVerifyRoute ? "page" : undefined}
                  >
                     <Icons name="scan-line" />
                     Verify
                  </Link>
                  {canParticipateInCommunity && (
                     <Link
                        to="/dashboard"
                        className={`tl-app-nav__primary-link ${isDashboardRoute ? "active" : ""}`}
                        aria-current={isDashboardRoute ? "page" : undefined}
                     >
                        <Icons name="dashboard" />
                        Dashboard
                     </Link>
                  )}
                  {canUseWorkspace && (
                     <Link
                        to="/workspace"
                        className={`tl-app-nav__primary-link ${isWorkspaceRoute ? "active" : ""}`}
                        aria-current={isWorkspaceRoute ? "page" : undefined}
                     >
                        <Icons name="shield-check" />
                        Workspace
                     </Link>
                  )}
               </nav>
            </div>

            <div className="tl-app-nav__actions">
               {canUseWorkspace && (
                  <Link
                     to="/workspace"
                     className={`tl-app-nav__mobile-workspace ${isWorkspaceRoute ? "active" : ""}`}
                     onClick={closeNavigationOverlays}
                     aria-label="Workspace"
                     aria-current={isWorkspaceRoute ? "page" : undefined}
                  >
                     <Icons name="shield-check" size={20} />
                  </Link>
               )}
               <GlobalSearch key={`${location.pathname}${location.search}`} />
               <NotificationPopover
                  open={notificationsOpen}
                  unreadCount={unreadCount}
                  active={isNotificationsRoute}
                  onOpenChange={handleNotificationOpenChange}
               />
               <div className="tl-app-nav__account" ref={dropdownRef}>
                  <button
                     ref={accountTriggerRef}
                     type="button"
                     className={`tl-app-nav__account-trigger ${isOpen ? "open" : ""}`}
                     onClick={() => {
                        setNotificationsOpen(false);
                        setIsOpen((v) => !v);
                     }}
                     aria-label={`Account menu for ${user?.username || "your account"}`}
                     aria-expanded={isOpen}
                     aria-controls={ACCOUNT_PANEL_ID}
                  >
                     <span className="tl-app-nav__account-avatar" aria-hidden="true">
                        {isPlatformStaff ? <Icons name="shield-user" /> : <Icons name="user" />}
                     </span>
                     <span className="tl-app-nav__account-copy">
                        <span className="tl-app-nav__account-name">@{user?.username}</span>
                        <span className="tl-app-nav__account-trust">
                           {professionalIdentity
                              ? professionalIdentity.role_label
                              : canParticipateInCommunity && reputationVisible
                                 ? `Trust ${displayTrustScore.toFixed(1)}`
                                 : (platformRoleLabel || "Platform staff")}
                        </span>
                     </span>
                     {isPlatformStaff && (
                        <span
                           className="tl-app-nav__platform-role"
                           aria-label={platformRoleLabel || "Platform staff"}
                        >
                           {platformRole === "PLATFORM_ADMIN" ? "Admin" : "Safety"}
                        </span>
                     )}
                     <span className={`tl-app-nav__chevron ${isOpen ? "rotated" : ""}`} aria-hidden="true">
                        <Icons name="chevron-down" color="#fff" />
                     </span>
                  </button>

                  {isOpen && (
                     <div className="tl-app-nav__account-panel" id={ACCOUNT_PANEL_ID}>
                        <div className="tl-app-nav__account-header">
                           <span className="tl-app-nav__panel-username">@{user?.username}</span>
                           <span className="tl-app-nav__panel-email">{user?.email}</span>
                           <div className="tl-app-nav__account-metadata">
                              {professionalIdentity ? (
                                 <span className="tl-app-nav__panel-role">
                                    {professionalIdentity.display_label}
                                 </span>
                              ) : canParticipateInCommunity && reputationVisible ? (
                                 <span className="tl-app-nav__panel-trust">
                                    Trust {displayTrustScore.toFixed(1)}
                                 </span>
                              ) : (
                                 <span className="tl-app-nav__panel-role">
                                    {platformRoleLabel || "Platform staff"}
                                 </span>
                              )}
                           </div>
                        </div>

                        <div className="tl-app-nav__account-links">
                           {canUsePlatformSafetyConsole && (
                              <Link
                                 to={managementDestination}
                                 className="tl-app-nav__account-link"
                                 onClick={() => setIsOpen(false)}
                              >
                                 <Icons name="landmark" />
                                 {canUseManagementConsole ? "Management Console" : "Platform Safety Console"}
                              </Link>
                           )}
                           {canParticipateInCommunity && (
                              <Link
                                 to="/profile"
                                 className={`tl-app-nav__account-link ${location.pathname === "/profile" ? "active" : ""}`}
                                 onClick={() => setIsOpen(false)}
                              >
                                 <Icons name="user" />
                                 My Public Profile
                              </Link>
                           )}
                           {professionalIdentity && (
                              <Link
                                 to="/partner-guidelines"
                                 className={`tl-app-nav__account-link ${location.pathname === "/partner-guidelines" ? "active" : ""}`}
                                 onClick={() => setIsOpen(false)}
                              >
                                 <Icons name="book-open" />
                                 Partner Guidelines
                              </Link>
                           )}
                           {LEGAL_PREVIEW_ENABLED && <>
                              <Link to="/terms-of-use" className="tl-app-nav__account-link" onClick={() => setIsOpen(false)}><Icons name="book-open" />Terms of Use</Link>
                              <Link to="/privacy-policy" className="tl-app-nav__account-link" onClick={() => setIsOpen(false)}><Icons name="lock" />Privacy Policy</Link>
                           </>}
                           <Link
                              to="/settings"
                              className={`tl-app-nav__account-link ${location.pathname === "/settings" ? "active" : ""}`}
                              onClick={() => setIsOpen(false)}
                           >
                              <Icons name="settings" />
                              Settings
                           </Link>

                           <div className="tl-app-nav__account-divider" role="presentation" />

                           <div className="tl-app-nav__theme-row">
                              <span className="tl-app-nav__theme-copy">
                                 <Icons name="palette" />
                                 <span>
                                    <strong>Dark mode</strong>
                                    <small>
                                       {themePreference === "system"
                                          ? `System · ${resolvedTheme === "dark" ? "Dark" : "Light"}`
                                          : resolvedTheme === "dark"
                                             ? "On"
                                             : "Off"}
                                    </small>
                                 </span>
                              </span>
                              <button
                                 type="button"
                                 role="switch"
                                 aria-checked={resolvedTheme === "dark"}
                                 className={`tl-app-nav__theme-switch ${resolvedTheme === "dark" ? "is-on" : ""}`}
                                 onClick={toggleDarkMode}
                                 aria-label={`Turn dark mode ${resolvedTheme === "dark" ? "off" : "on"}`}
                              >
                                 <span aria-hidden="true" />
                              </button>
                           </div>
                        </div>

                        <div className="tl-app-nav__account-action">
                           <Button
                              variant="destructive"
                              density="compact"
                              fullWidth
                              leadingIcon={<Icons name="logout" />}
                              className="tl-app-nav__logout"
                              onClick={() => {
                                 setIsOpen(false);
                                 explicitLogoutRef.current = true;
                                 navigate("/login", { replace: true, state: null });
                              }}
                           >
                              Log Out
                           </Button>
                        </div>
                     </div>
                  )}
               </div>
            </div>

         </header>

         {/* ── Mobile Bottom Tab Bar ── */}
         <nav className="mobile-bottom-bar" aria-label="Mobile primary navigation">
            <Link
               to="/community"
               className={`bottom-tab ${isCommunityRoute ? "active" : ""}`}
               onClick={closeNavigationOverlays}
               aria-current={isCommunityRoute ? "page" : undefined}
            >
               <Icons name="globe" size={20} />
               <span>Community</span>
            </Link>
            {canParticipateInCommunity ? (
               <Link
                  to="/dashboard"
                  className={`bottom-tab ${isDashboardRoute ? "active" : ""}`}
                  onClick={closeNavigationOverlays}
                  aria-current={isDashboardRoute ? "page" : undefined}
               >
                  <Icons name="dashboard" size={20} />
                  <span>Dashboard</span>
               </Link>
            ) : canUsePlatformSafetyConsole ? (
               <Link
                  to={managementDestination}
                  className={`bottom-tab ${isManagementRoute ? "active" : ""}`}
                  onClick={closeNavigationOverlays}
                  aria-current={isManagementRoute ? "page" : undefined}
               >
                  <Icons name="landmark" size={20} />
                  <span>{canUseManagementConsole ? "Manage" : "Safety"}</span>
               </Link>
            ) : canUseWorkspace ? (
               <Link
                  to="/workspace"
                  className="bottom-tab"
                  onClick={closeNavigationOverlays}
               >
                  <Icons name="shield-check" size={20} />
                  <span>Workspace</span>
               </Link>
            ) : null}
            <Link
               to="/verify"
               className={`bottom-tab bottom-tab--verify ${isVerifyRoute ? "active" : ""}`}
               onClick={closeNavigationOverlays}
               aria-current={isVerifyRoute ? "page" : undefined}
            >
               <span className="bottom-tab__verify-icon" aria-hidden="true">
                  <Icons name="scan-line" size={24} />
               </span>
               <span className="bottom-tab__verify-label">Verify</span>
            </Link>
            {canParticipateInCommunity && (
               <Link
                  to="/profile"
                  className={`bottom-tab ${isProfileRoute ? "active" : ""}`}
                  onClick={closeNavigationOverlays}
                  aria-current={isProfileRoute ? "page" : undefined}
               >
                  <Icons name="user" size={20} />
                  <span>Profile</span>
               </Link>
            )}
            <Link
               to="/settings"
               className={`bottom-tab ${isSettingsRoute ? "active" : ""}`}
               onClick={closeNavigationOverlays}
               aria-current={isSettingsRoute ? "page" : undefined}
            >
               <Icons name="settings" size={20} />
               <span>Settings</span>
            </Link>
         </nav>
      </>
   );
}

export default NavigationBar;
