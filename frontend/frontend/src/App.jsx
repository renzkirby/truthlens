import "./App.css";
import LandingPage from "./Pages/LandingPage";
import CommunityFeed from "./Pages/CommunityFeed";
import LoginPage from "./Pages/LoginPage";
import RegisterPage from "./Pages/RegisterPage";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import PrivateRoute from "./components/PrivateRoute";
import { LegalPolicySessionProvider } from "./components/legal/LegalPolicyGate";
import CreateThreadPage from "./Pages/CreateThreadPage";
import UserProfile from "./Pages/UserProfile.jsx";
import ThreadDetailPage from "./Pages/ThreadDetailPage";
import VerifyPage from "./Pages/VerifyPage.jsx";
import WorkspacePage from "./Pages/WorkspacePage.jsx";
import InvestigationWorkspacePage from "./Pages/InvestigationWorkspacePage.jsx";
import VerifyEmailPage from "./Pages/VerifyEmailPage.jsx";
import Toast from "./components/Toast";
import UserHub from "./Pages/UserHub.jsx";
import NotificationPage from "./Pages/NotificationPage.jsx";
import GovernanceNoticePage from "./Pages/GovernanceNoticePage.jsx";
import PartnerOrganizationGuidelinesPage from "./Pages/PartnerOrganizationGuidelinesPage.jsx";
import CommunityGuidelinesPage from "./Pages/CommunityGuidelinesPage.jsx";
import LegalPolicyPage from "./Pages/LegalPolicyPage.jsx";
import { LEGAL_PREVIEW_ENABLED } from "./utils/legalPolicyPreview";
import CommunityStandingPage from "./Pages/CommunityStandingPage.jsx";
import CommunityModerationOutcomePage from "./Pages/CommunityModerationOutcomePage.jsx";
import SettingsPage from "./Pages/SettingsPage.jsx";
import DeepAnalysisPage from "./Pages/DeepAnalysisPage.jsx";
import OnboardingPage from "./Pages/OnboardingPage.jsx";
import ForgotPasswordPage from "./Pages/ForgotPasswordPage.jsx";
import ResetPasswordPage from "./Pages/ResetPasswordPage.jsx";
import RootRedirect from "./components/RootRedirect";
import OrganizationInvitationPage from "./Pages/OrganizationInvitationPage.jsx";
import PlatformStaffInvitationPage from "./Pages/PlatformStaffInvitationPage.jsx";
import PartnersPage from "./Pages/PartnersPage.jsx";
import PartnerProfilePage from "./Pages/PartnerProfilePage.jsx";
import PartnerPostPage from "./Pages/PartnerPostPage.jsx";
import PartnerPublishingPage from "./Pages/PartnerPublishingPage.jsx";
import { PARTNER_ORGANIZATION_POSTS_ENABLED } from "./config/featureFlags.js";
import PublicFactCheckPage from "./Pages/PublicFactCheckPage.jsx";
import AppShell from "./components/app/AppShell.jsx";
import PublicShell from "./components/public/PublicShell.jsx";
import AccountActionShell from "./components/account/AccountActionShell.jsx";
import OnboardingShell from "./components/account/OnboardingShell.jsx";
import WorkspaceShell from "./components/workspace/WorkspaceShell.jsx";
import ManagementRoute from "./components/ManagementRoute.jsx";
import CommunityParticipantRoute from "./components/CommunityParticipantRoute.jsx";
import ManagementConsoleShell from "./components/management/ManagementConsoleShell.jsx";
import ManagementOverviewPage from "./Pages/ManagementOverviewPage.jsx";
import ManagementLandingPage from "./Pages/ManagementLandingPage.jsx";
import ManagementLandingPagePreview from "./Pages/ManagementLandingPagePreview.jsx";
import ManagementOrganizationsPage from "./Pages/ManagementOrganizationsPage.jsx";
import ManagementOrganizationCreatePage from "./Pages/ManagementOrganizationCreatePage.jsx";
import ManagementOrganizationDetailPage from "./Pages/ManagementOrganizationDetailPage.jsx";
import ManagementMembershipsPage from "./Pages/ManagementMembershipsPage.jsx";
import ManagementMembershipDetailPage from "./Pages/ManagementMembershipDetailPage.jsx";
import ManagementInvitationsPage from "./Pages/ManagementInvitationsPage.jsx";
import ManagementInvitationDetailPage from "./Pages/ManagementInvitationDetailPage.jsx";
import ManagementGovernanceAuditPage from "./Pages/ManagementGovernanceAuditPage.jsx";
import ManagementGovernanceAuditDetailPage from "./Pages/ManagementGovernanceAuditDetailPage.jsx";
import ManagementPipelineHealthPage from "./Pages/ManagementPipelineHealthPage.jsx";
import ManagementPipelineRunDetailPage from "./Pages/ManagementPipelineRunDetailPage.jsx";
import ManagementSafetyReviewPage from "./Pages/ManagementSafetyReviewPage.jsx";
import ManagementSafetyAuditPage from "./Pages/ManagementSafetyAuditPage.jsx";
import ManagementPlatformStaffPage from "./Pages/ManagementPlatformStaffPage.jsx";
import PartnershipApplicationPage from "./Pages/PartnershipApplicationPage.jsx";
import ManagementPartnershipApplicationsPage from "./Pages/ManagementPartnershipApplicationsPage.jsx";
import ManagementPartnershipApplicationDetailPage from "./Pages/ManagementPartnershipApplicationDetailPage.jsx";


function CommunityFactCheckPage() {
   return (
      <div
         style={{
            "--tl-public-gutter-left": "var(--tl-space-6)",
            "--tl-public-gutter-right": "var(--tl-space-6)",
         }}
      >
         <PublicFactCheckPage />
      </div>
   );
}

function App() {
   return (
      <>
         <Toast />
         <BrowserRouter>
            <LegalPolicySessionProvider>
            <Routes>
               <Route element={<PublicShell />}>
                  <Route path="/landing" element={<LandingPage />} />
                  <Route path="/landing-page" element={<Navigate to="/landing" replace />} />
                  <Route path="/partners" element={<PartnersPage />} />
                  <Route path="/partners/apply" element={<PartnershipApplicationPage />} />
                  <Route path="/partner-guidelines" element={<PartnerOrganizationGuidelinesPage />} />
                  <Route path="/community-guidelines" element={<CommunityGuidelinesPage />} />
                  {LEGAL_PREVIEW_ENABLED && <Route path="/terms-of-use" element={<LegalPolicyPage key="terms" documentKey="terms" />} />}
                  {LEGAL_PREVIEW_ENABLED && <Route path="/privacy-policy" element={<LegalPolicyPage key="privacy" documentKey="privacy" />} />}
                  <Route path="/partners/:slug" element={<PartnerProfilePage />} />
                  {PARTNER_ORGANIZATION_POSTS_ENABLED && <Route path="/partner-posts/:postId" element={<PartnerPostPage />} />}
                  <Route path="/partners/:slug/fact-checks/:publicationId" element={<PublicFactCheckPage />} />
               </Route>
               <Route path="/login" element={<LoginPage />} />
               <Route path="/register" element={<RegisterPage />} />
               <Route path="/forgot-password" element={<ForgotPasswordPage />} />
               <Route path="/reset-password/:uid/:token" element={<ResetPasswordPage />} />
               <Route path="/" element={<RootRedirect />} />
               <Route path="/verify-email" element={<VerifyEmailPage />} />
               <Route element={<AccountActionShell />}>
                  <Route path="/organization-invitations/:token" element={<OrganizationInvitationPage />} />
                  <Route path="/platform-staff-invitations/:token" element={<PlatformStaffInvitationPage />} />
               </Route>

               {/* Protected Routes - accessible to any authenticated user */}
               <Route element={<PrivateRoute />}>
                  <Route element={<ManagementRoute />}>
                     <Route path="/management/content/landing-page/preview" element={<ManagementLandingPagePreview />} />
                     <Route element={<ManagementConsoleShell />}>
                        <Route path="/management/content/landing-page" element={<ManagementLandingPage />} />
                        <Route path="/management" element={<ManagementOverviewPage />} />
                        <Route path="/management/platform-staff" element={<ManagementPlatformStaffPage />} />
                        <Route path="/management/partnership-applications" element={<ManagementPartnershipApplicationsPage />} />
                        <Route
                           path="/management/partnership-applications/:applicationId"
                           element={<ManagementPartnershipApplicationDetailPage />}
                        />
                        <Route path="/management/organizations" element={<ManagementOrganizationsPage />} />
                        <Route path="/management/organizations/new" element={<ManagementOrganizationCreatePage />} />
                        <Route
                           path="/management/organizations/:organizationId"
                           element={<ManagementOrganizationDetailPage />}
                        />
                        <Route path="/management/memberships" element={<ManagementMembershipsPage />} />
                        <Route
                           path="/management/memberships/:membershipId"
                           element={<ManagementMembershipDetailPage />}
                        />
                        <Route path="/management/invitations" element={<ManagementInvitationsPage />} />
                        <Route
                           path="/management/invitations/:invitationId"
                           element={<ManagementInvitationDetailPage />}
                        />
                        <Route path="/management/safety" element={<ManagementSafetyReviewPage />} />
                        <Route path="/management/safety/audit" element={<ManagementSafetyAuditPage />} />
                        <Route path="/management/audit" element={<ManagementGovernanceAuditPage />} />
                        <Route
                           path="/management/partner-guidelines"
                           element={<PartnerOrganizationGuidelinesPage />}
                        />
                        <Route
                           path="/management/audit/:eventId"
                           element={<ManagementGovernanceAuditDetailPage />}
                        />
                        <Route path="/management/pipeline" element={<ManagementPipelineHealthPage />} />
                        <Route
                           path="/management/pipeline/runs/:runId"
                           element={<ManagementPipelineRunDetailPage />}
                        />
                     </Route>
                  </Route>

                  <Route element={<OnboardingShell />}>
                     <Route path="/onboarding" element={<OnboardingPage />} />
                  </Route>

                  <Route element={<AppShell />}>
                     <Route path="/community" element={<CommunityFeed />} />
                     <Route path="/community/partners/:slug" element={<PartnerProfilePage />} />
                     {PARTNER_ORGANIZATION_POSTS_ENABLED && <Route path="/community/partner-posts/:postId" element={<PartnerPostPage />} />}
                     {PARTNER_ORGANIZATION_POSTS_ENABLED && <Route path="/community/organizations/:organizationId/posts" element={<PartnerPublishingPage />} />}
                     <Route
                        path="/community/partners/:slug/fact-checks/:publicationId"
                        element={<CommunityFactCheckPage />}
                     />
                     <Route element={<CommunityParticipantRoute />}>
                        <Route path="/dashboard" element={<UserHub />} />
                        <Route path="/community-standing" element={<CommunityStandingPage />} />
                        <Route path="/thread/create" element={<CreateThreadPage />} />
                        <Route path="/profile" element={<UserProfile />} />
                     </Route>
                     <Route path="/verify" element={<VerifyPage />} />
                     <Route path="/thread/detail/:threadId" element={<ThreadDetailPage />} />
                     <Route path="/analysis/:claimId" element={<DeepAnalysisPage />} />
                     <Route path="/user/:username" element={<UserProfile />} />
                     <Route path="/settings" element={<SettingsPage />} />
                     <Route path="/notifications" element={<NotificationPage />} />
                     <Route
                        path="/community/moderation/outcomes/:decisionId"
                        element={<CommunityModerationOutcomePage />}
                     />
                     <Route path="/governance/:noticeId" element={<GovernanceNoticePage />} />
                     <Route path="/partner-guidelines" element={<PartnerOrganizationGuidelinesPage />} />

                     {/* Capability-driven operational workspace */}
                     <Route element={<PrivateRoute requireWorkspace />}>
                        <Route element={<WorkspaceShell />}>
                           <Route path="/workspace" element={<WorkspacePage />} />
                           <Route path="/workspace/intake" element={<WorkspacePage />} />
                           <Route path="/workspace/investigations" element={<WorkspacePage />} />
                           <Route path="/workspace/investigations/:assignmentId" element={<InvestigationWorkspacePage />} />
                           <Route path="/workspace/factual-corrections" element={<WorkspacePage />} />
                           <Route path="/workspace/factual-corrections/:requestId" element={<WorkspacePage />} />
                        </Route>

                        <Route path="/moderation" element={<Navigate to="/workspace" replace />} />
                     </Route>
                  </Route>
               </Route>
            </Routes>
            </LegalPolicySessionProvider>
         </BrowserRouter>
      </>
   );
}

export default App;
