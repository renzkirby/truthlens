/**
 * Register Page (Account Creation)
 * ══════════════════════════════════════════════════════════════════
 * User registration interface for creating new TruthLens accounts.
 *
 * Features:
 *   - Username, email, and password input
 *   - Show/hide password toggle
 *   - Account creation with backend validation
 *   - Switch to login if user already has account
 *   - Google account registration
 *   - Redirect to requested page after registration
 *
 * State:
 *   - Form inputs: username, email, password
 *   - UI state: showPassword
 *   - Error handling for registration failures
 */

import { useRef, useState } from "react";
import useLegalPreviewDocuments from "../hooks/useLegalPreviewDocuments";
import LegalAgreementCheckbox from "../components/legal/LegalAgreementCheckbox";
import { LEGAL_PREVIEW_ENABLED, agreementMatches } from "../utils/legalPolicyPreview";
import { useAuth } from "../hooks/useAuth";
import { useNavigate, useLocation, Link } from "react-router-dom";
import Icons from "../components/Icons.jsx";
import Button from "../components/ui/Button.jsx";
import Input from "../components/ui/Input.jsx";
import { useGoogleLogin } from "@react-oauth/google";
import AuthShell from "../components/auth/AuthShell.jsx";

// ── Utilities & Constants ──
import { buildApiUrl, resolveApiEndpoint } from "../utils/api";
import { safeUserFacingDetail, userFacingErrorMessage } from "../utils/userFacingError";
import { resolveAuthDestination } from "../utils/authNavigation";

// ── Styles ──
import "../components/account/AccountForm.css";

function RegisterPage() {
   const { login, authFetch } = useAuth();
   const policyPreview = useLegalPreviewDocuments();
   const [agreement, setAgreement] = useState(null);
   const googleAgreementRef = useRef(null);
   const policyReady = !LEGAL_PREVIEW_ENABLED || agreementMatches(agreement, policyPreview.documents);
   const navigate = useNavigate();
   const location = useLocation();
   const from = resolveAuthDestination(location.state?.from, "/community");
   const [error, setError] = useState("");
   const [fieldErrors, setFieldErrors] = useState({});
   const [showPassword, setShowPassword] = useState(false);
   const [formValues, setFormValues] = useState({
      username: "",
      email: "",
      password: "",
   });

   const googleLoginEndpoint = resolveApiEndpoint("GOOGLE_LOGIN");
   const [isSigningIn, setIsSigningIn] = useState(false);

   // ── Google OAuth Hook ──
   const loginWithGoogle = useGoogleLogin({
      onSuccess: async (tokenResponse) => {
         if (isSigningIn) return;
         const googleAgreement = googleAgreementRef.current;
         googleAgreementRef.current = null;
         if (LEGAL_PREVIEW_ENABLED && !googleAgreement) return;

         setIsSigningIn(true);
         setError("");
         setFieldErrors({});

         try {
            const response = await fetch(googleLoginEndpoint, {
               method: "POST",
               headers: {
                  "Content-Type": "application/json",
               },
               body: JSON.stringify({
                  access_token: tokenResponse.access_token,
               }),
            });

            const data = await response.json().catch(() => ({}));

            if (!response.ok || !data?.access) {
               setError(userFacingErrorMessage(
                  { status: response.status, detail: data?.detail },
                  {
                     fallback: "We couldn't continue with Google. Please try again.",
                     authMessage: "Google sign-in could not be verified. Start the Google sign-in again.",
                     validationMessage: "Google sign-in could not be completed with that account response.",
                     rateLimitMessage: "Too many account requests were made in a short period. Wait a moment before trying again.",
                     serviceMessage: "Google account registration is temporarily unavailable. Try again shortly.",
                  },
               ));
               return;
            }

            const authenticatedUser = await login(data.access, data.refresh);

            if (!authenticatedUser) {
               throw new Error("Unable to load the authenticated user.");
            }

            if (LEGAL_PREVIEW_ENABLED && googleAgreement) {
               try {
                  await authFetch(buildApiUrl("legal/acceptance/"), { method: "POST", body: googleAgreement }, data.access);
               } catch {
                  // The protected-route preview gate will require a fresh agreement if recording failed.
               }
            }

            if (authenticatedUser.has_completed_onboarding === false) {
               navigate("/onboarding", {
                  replace: true,
                  state: {
                     from,
                  },
               });

               return;
            }

            navigate(from, {
               replace: true,
            });
         } catch (err) {
            console.error("Google registration error:", err);

            setError(userFacingErrorMessage(err, {
               fallback: "We couldn't continue with Google. Please try again.",
               networkMessage: "TruthLens couldn't be reached after Google sign-in. Check your connection and try again.",
               serviceMessage: "Google account registration is temporarily unavailable. Try again shortly.",
            }));
         } finally {
            setIsSigningIn(false);
         }
      },

      onError: () => {
         googleAgreementRef.current = null;
         console.error("Google Sign-In Error");

         setError("Google sign-in could not be completed. Start the Google sign-in again.");
      },
   });

   const handleInputChange = (event) => {
      const { name, value } = event.target;

      setFormValues((current) => ({
         ...current,
         [name]: value,
      }));

      setFieldErrors((current) => ({
         ...current,
         [name]: "",
      }));

      setError("");
   };

   const redirectAfterRegister = ({ isNewAccount = false, verificationEmailSent = null } = {}) => {
      if (isNewAccount) {
         navigate("/onboarding", {
            replace: true,
            state: {
               from,
               verificationEmailSent,
            },
         });

         return;
      }

      navigate(from, {
         replace: true,
      });
   };

   const normalizeRegistrationFieldMessage = (field, value) => {
      const message = Array.isArray(value)
         ? value.map(safeUserFacingDetail).filter(Boolean).join(" ")
         : safeUserFacingDetail(value);
      const normalized = message.toLowerCase();

      if (field === "username" && /already|taken|exists/.test(normalized)) {
         return "That username is already in use. Choose a different username.";
      }

      if (field === "email" && /already|exists|registered|associated/.test(normalized)) {
         return "An account is already associated with that email address. Try signing in or resetting your password.";
      }

      if (field === "email" && /valid|invalid|format/.test(normalized)) {
         return "Enter a valid email address.";
      }

      return message;
   };

   const normalizeRegistrationErrors = (data) => {
      const fields = {};

      if (!data || typeof data !== "object") {
         return {
            form: "Unable to create your account. Please try again.",
            fields,
         };
      }

      if (data.username) {
         fields.username = normalizeRegistrationFieldMessage("username", data.username);
      }

      if (data.email) {
         fields.email = normalizeRegistrationFieldMessage("email", data.email);
      }

      if (data.password) {
         fields.password = normalizeRegistrationFieldMessage("password", data.password);
      }

      Object.keys(fields).forEach((field) => {
         if (!fields[field]) delete fields[field];
      });

      return {
         form:
            safeUserFacingDetail(data.detail) ||
            safeUserFacingDetail(data.non_field_errors),
         fields,
      };
   };
   /**
    * Handle form submission and account creation
    * Posts credentials to backend, stores tokens, redirects on success
    */
   const handleSubmit = async () => {
      if (isSigningIn || !policyReady) return;

      const username = formValues.username.trim();
      const email = formValues.email.trim().toLowerCase();
      const nextFieldErrors = {};

      if (!username) {
         nextFieldErrors.username = "Enter a username.";
      }

      if (!email) {
         nextFieldErrors.email = "Enter a valid email address.";
      } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
         nextFieldErrors.email = "Enter a valid email address.";
      }

      if (!formValues.password) {
         nextFieldErrors.password = "Enter a password.";
      }

      if (Object.keys(nextFieldErrors).length > 0) {
         setFieldErrors(nextFieldErrors);
         setError("Check the highlighted information and try again.");
         return;
      }

      setIsSigningIn(true);
      setError("");
      setFieldErrors({});

      const registerEndpoint = resolveApiEndpoint("REGISTER");

      try {
         const response = await fetch(registerEndpoint, {
            method: "POST",
            headers: {
               "Content-Type": "application/json",
            },
            body: JSON.stringify({
               username,
               email,
               password: formValues.password,
               ...(LEGAL_PREVIEW_ENABLED ? { legal_preview_agreement: agreement } : {}),
            }),
         });

         const data = await response.json().catch(() => ({}));

         if (!response.ok) {
            if (LEGAL_PREVIEW_ENABLED && response.status === 400 && data?.detail) {
               setAgreement(null);
               policyPreview.retry();
            }
            if ([400, 422].includes(response.status)) {
               const normalized = normalizeRegistrationErrors(data);
               setFieldErrors(normalized.fields);

               if (normalized.form || Object.keys(normalized.fields).length === 0) {
                  setError(
                     normalized.form ||
                        userFacingErrorMessage(
                           { status: response.status, detail: data?.detail },
                           {
                              fallback: "We couldn't create your account. Check your information and try again.",
                              validationMessage: "Check your account information and try again.",
                           },
                        ),
                  );
               }
            } else {
               setError(userFacingErrorMessage(
                  { status: response.status, detail: data?.detail },
                  {
                     fallback: "We couldn't create your account. Please try again.",
                     rateLimitMessage: "Too many account requests were made in a short period. Wait a moment before trying again.",
                     serviceMessage: "Account registration is temporarily unavailable. Try again shortly.",
                  },
               ));
            }
            return;
         }

         if (!data?.access || !data?.refresh) {
            throw new Error("Registration succeeded without authentication tokens.");
         }

         await login(data.access, data.refresh);

         redirectAfterRegister({
            isNewAccount: true,
            verificationEmailSent: data.verification_email_sent === true,
         });
      } catch (err) {
         console.error("Registration error:", err);

         setError(userFacingErrorMessage(err, {
            fallback: "We couldn't create your account. Please try again.",
            networkMessage: "TruthLens couldn't be reached. Check your internet connection and try registering again.",
            serviceMessage: "Account registration is temporarily unavailable. Try again shortly.",
         }));
      } finally {
         setIsSigningIn(false);
      }
   };

   return (
      <AuthShell
         eyebrow="TruthLens Community"
         title="Build a more credible information space."
         description="Create your account to investigate questionable claims, contribute evidence, and take part in community verification."
         highlights={[
            "Review claims with AI-assisted analysis",
            "Contribute evidence to community investigations",
            "Build credibility through meaningful participation",
         ]}
      >
         <div className="account-form">
            <div className="account-form__header">
               <p className="account-form__eyebrow">Join TruthLens</p>

               <h1 className="account-form__title">Create your account</h1>

               <p className="account-form__description">Get started with a free TruthLens account.</p>
            </div>

            <form
               onSubmit={(event) => {
                  event.preventDefault();
                  handleSubmit();
               }}
               noValidate
            >
               {error && (
                  <div className="account-form__alert" role="alert" aria-live="polite">
                     <Icons name="alert-triangle" size={16} aria-hidden="true" />

                     <span>{error}</span>
                  </div>
               )}

               {/* username */}
               <div className="account-field">
                  <label className="account-field__label" htmlFor="register-username">
                     Username
                  </label>
                  <Input
                     id="register-username"
                     type="text"
                     name="username"
                     density="comfortable"
                     surface="subtle"
                     leadingIcon={<Icons name="user" size={18} aria-hidden="true" />}
                     autoComplete="username"
                     placeholder="Choose a username"
                     value={formValues.username}
                     onChange={handleInputChange}
                     aria-invalid={Boolean(fieldErrors.username)}
                     aria-describedby={fieldErrors.username ? "register-username-error" : undefined}
                     disabled={isSigningIn}
                     required
                  />
                  {fieldErrors.username && (
                     <p id="register-username-error" className="account-field__error" role="alert">
                        {fieldErrors.username}
                     </p>
                  )}
               </div>

               {/* email */}
               <div className="account-field">
                  <label className="account-field__label" htmlFor="register-email">
                     Email Address
                  </label>
                  <Input
                     id="register-email"
                     type="email"
                     name="email"
                     density="comfortable"
                     surface="subtle"
                     leadingIcon={<Icons name="mail" size={18} aria-hidden="true" />}
                     autoComplete="email"
                     placeholder="you@example.com"
                     value={formValues.email}
                     onChange={handleInputChange}
                     aria-invalid={Boolean(fieldErrors.email)}
                     aria-describedby={fieldErrors.email ? "register-email-error" : undefined}
                     disabled={isSigningIn}
                     required
                  />
                  {fieldErrors.email && (
                     <p id="register-email-error" className="account-field__error" role="alert">
                        {fieldErrors.email}
                     </p>
                  )}
               </div>

               {/* password */}
               <div className="account-field account-field--text-toggle">
                  <label className="account-field__label" htmlFor="register-password">
                     Password
                  </label>
                  <Input
                     id="register-password"
                     type={showPassword ? "text" : "password"}
                     name="password"
                     density="comfortable"
                     surface="subtle"
                     leadingIcon={<Icons name="shield" size={18} aria-hidden="true" />}
                     trailingAdornment={
                        <button
                           type="button"
                           className="account-password-toggle"
                           onClick={() => setShowPassword((current) => !current)}
                           aria-label={showPassword ? "Hide password" : "Show password"}
                           aria-pressed={showPassword}
                           disabled={isSigningIn}
                        >
                           <Icons name={showPassword ? "eye-off" : "eye"} size={16} aria-hidden="true" />

                           <span>{showPassword ? "Hide" : "Show"}</span>
                        </button>
                     }
                     autoComplete="new-password"
                     placeholder="Create a strong password"
                     value={formValues.password}
                     onChange={handleInputChange}
                     aria-invalid={Boolean(fieldErrors.password)}
                     aria-describedby={
                        fieldErrors.password ? "register-password-error" : "register-password-hint"
                     }
                     disabled={isSigningIn}
                     required
                  />
                  {fieldErrors.password ? (
                     <p id="register-password-error" className="account-field__error" role="alert">
                        {fieldErrors.password}
                     </p>
                  ) : (
                     <p id="register-password-hint" className="account-field__hint">
                        Use a password that is difficult to guess and not commonly used.
                     </p>
                  )}
               </div>

               {LEGAL_PREVIEW_ENABLED && (
                  <div className="legal-registration-agreement">
                     <p className="legal-preview-note">Draft documents — acknowledgment is not legal agreement or consent to data processing.</p>
                     {policyPreview.loading && <p role="status">Loading legal documents…</p>}
                     {policyPreview.error && <p role="alert">Legal documents are unavailable. <button type="button" onClick={policyPreview.retry}>Try again</button></p>}
                     {policyPreview.documents && <LegalAgreementCheckbox documents={policyPreview.documents} agreement={agreement} onChange={setAgreement} disabled={isSigningIn} />}
                  </div>
               )}
               <Button
                  type="submit"
                  variant="primary"
                  density="comfortable"
                  loading={isSigningIn}
                  loadingLabel="Creating account…"
                  trailingIcon={<Icons name="arrow-right" size={18} aria-hidden="true" />}
                  fullWidth
                  disabled={isSigningIn || !policyReady}
               >
                  Create account
               </Button>
            </form>

            <div className="account-form__prompt">
               Already have an account?{" "}
               <Link
                  to="/login"
                  state={{
                     from,
                  }}
               >
                  Sign in
               </Link>
            </div>

            <div className="account-form__divider">
               <span>OR</span>
            </div>

            <button
               type="button"
               className="account-google-button"
               onClick={() => {
                  if (!policyReady || isSigningIn) return;
                  googleAgreementRef.current = LEGAL_PREVIEW_ENABLED ? agreement : null;
                  loginWithGoogle();
               }}
               disabled={isSigningIn || !policyReady}
               aria-label="Continue with Google"
            >
               <div className="account-google-button__state" />

               <div className="account-google-button__content">
                  <div className="account-google-button__icon">
                     <svg
                        version="1.1"
                        xmlns="http://www.w3.org/2000/svg"
                        viewBox="0 0 48 48"
                        aria-hidden="true"
                        focusable="false"
                     >
                        <path
                           fill="#EA4335"
                           d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
                        />

                        <path
                           fill="#4285F4"
                           d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
                        />

                        <path
                           fill="#FBBC05"
                           d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
                        />

                        <path
                           fill="#34A853"
                           d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
                        />

                        <path fill="none" d="M0 0h48v48H0z" />
                     </svg>
                  </div>

                  <span className="account-google-button__label">Continue with Google</span>

                  <span className="account-google-button__hidden-text" aria-hidden="true">
                     Continue with Google
                  </span>
               </div>
            </button>
         </div>
      </AuthShell>
   );
}

export default RegisterPage;
