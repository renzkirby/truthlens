/**
 * Login Page (Authentication)
 *
 * Features:
 * - Username/email and password authentication
 * - Persistent sessions with Remember Me
 * - Show/hide password toggle
 * - Password reset flow
 * - Google OAuth authentication
 * - Redirect to requested route after login
 * - Success/error feedback
 */

import { useState, useEffect, useRef } from "react";
import { useAuth } from "../hooks/useAuth";
import { useNavigate, useLocation, Link } from "react-router-dom";
import Icons from "../components/Icons.jsx";
import Button from "../components/ui/Button.jsx";
import Input from "../components/ui/Input.jsx";
import { useGoogleLogin } from "@react-oauth/google";
import AuthShell from "../components/auth/AuthShell.jsx";
import AuthRouteLoader from "../components/AuthRouteLoader.jsx";
import LegalPolicyLinks from "../components/legal/LegalPolicyLinks";
import { useNotification } from "../hooks/useNotification";
// ── Utilities & Constants ──
import { resolveApiEndpoint } from "../utils/api";
import { userFacingErrorMessage } from "../utils/userFacingError";
import {
   getDefaultAuthenticatedDestination,
   resolveAuthDestination,
} from "../utils/authNavigation";

// ── Styles ──
import "../components/account/AccountForm.css";

function LoginPage() {
   const {
      login,
      user,
      loading,
      sessionRestoreError,
      retrySessionRestore,
   } = useAuth();
   const navigate = useNavigate();
   const location = useLocation();
   const [showPassword, setShowPassword] = useState(false);
   const [showGoogleNotice, setShowGoogleNotice] = useState(false);
   const googleButtonRef = useRef(null);
   const googleNoticeRef = useRef(null);
   const [isSigningIn, setIsSigningIn] = useState(false);
   const [justLoggedIn, setJustLoggedIn] = useState(false);
   const loginEndpoint = resolveApiEndpoint("LOGIN");
   const googleLoginEndpoint = resolveApiEndpoint("GOOGLE_LOGIN");
   const from = resolveAuthDestination(location.state?.from, null);

   const [error, setError] = useState(null);
   const [fieldErrors, setFieldErrors] = useState({});
   const [formValues, setFormValues] = useState({
      username: "",
      password: "",
      remember_me: false,
   });
   const { addToast } = useNotification();

   // A browser profile has one active TruthLens identity. Restored sessions
   // leave the sign-in route immediately; switching accounts must begin with
   // an explicit logout/account-switch action.
   useEffect(() => {
      if (loading) {
         return;
      }

      if (user) {
         if (justLoggedIn) {
            addToast({
               type: "success",
               title: "Signed in",
               message: "Welcome back to TruthLens.",
               duration: 3000,
            });
         }

         setJustLoggedIn(false);

         const destination = from || getDefaultAuthenticatedDestination(user);

         navigate(destination, {
            replace: true,
         });
         return;
      }

      if (justLoggedIn) {
         setJustLoggedIn(false);
         setError("Your session could not be restored. Please sign in again.");
      }
   }, [user, loading, justLoggedIn, from, navigate, addToast]);

   const handleInputChange = (event) => {
      const { name, value } = event.target;
      setFormValues({
         ...formValues,
         [name]: value,
      });
      setFieldErrors((current) => {
         if (!current[name]) return current;
         const next = { ...current };
         delete next[name];
         return next;
      });
      setError(null);
   };

   /**
    * Handle remember me checkbox toggle
    * @param {Event} e - Checkbox change event
    */
   const handleCheckbox = (e) => {
      setFormValues({
         ...formValues,
         remember_me: e.target.checked,
      });
   };

   /**
    * Handle form submission and authentication
    * Posts credentials to backend, stores tokens, redirects on success
    */
   const handleSubmit = async () => {
      if (isSigningIn) return;

      const identifier = formValues.username.trim();
      const nextFieldErrors = {};

      if (!identifier) {
         nextFieldErrors.username = "Enter your username or email.";
      }
      if (!formValues.password) {
         nextFieldErrors.password = "Enter your password.";
      }

      if (Object.keys(nextFieldErrors).length > 0) {
         setFieldErrors(nextFieldErrors);
         setError(null);
         return;
      }

      setIsSigningIn(true);
      setError(null);
      setFieldErrors({});

      try {
         const response = await fetch(loginEndpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
               username: identifier,
               password: formValues.password,
               remember_me: formValues.remember_me,
            }),
         });

         const data = await response.json().catch(() => ({}));

         if (response.ok && data?.access && data?.refresh) {
            await login(data.access, data.refresh, formValues.remember_me);
            setJustLoggedIn(true);
            return;
         }

         setError(userFacingErrorMessage(
            { status: response.status, detail: data?.detail },
            {
               fallback: "We couldn't sign you in. Please try again.",
               authMessage: "Incorrect sign-in details. Check your username or email and password, then try again.",
               validationMessage: "Check your sign-in details and try again.",
               rateLimitMessage: "Too many sign-in attempts were made in a short period. Wait a moment before trying again.",
               serviceMessage: "Sign-in is temporarily unavailable. Try again shortly.",
            },
         ));
      } catch (err) {
         setError(
            err?.code === "SESSION_INITIALIZATION_FAILED"
               ? err.message
               : userFacingErrorMessage(err, {
                    fallback: "We couldn't sign you in. Please try again.",
                    networkMessage: "TruthLens couldn't be reached. Check your internet connection and try signing in again.",
                    serviceMessage: "Sign-in is temporarily unavailable. Try again shortly.",
                 }),
         );
         console.error("Login error:", err);
      } finally {
         setIsSigningIn(false);
      }
   };

   // ── Google OAuth Hook ──
   const loginWithGoogle = useGoogleLogin({
      onSuccess: async (tokenResponse) => {
         // console.log("Google Access Token:", tokenResponse.access_token);
         setIsSigningIn(true);
         setError(null);

         try {
            const response = await fetch(googleLoginEndpoint, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({
                  access_token: tokenResponse.access_token,
               }),
            });

            const data = await response.json().catch(() => ({}));

            // console.log("Django Authentication Response:", data);

            if (response.ok && data?.access && data?.refresh) {
               await login(data.access, data.refresh, true);
               setJustLoggedIn(true);
               return;
            }

            setError(userFacingErrorMessage(
               { status: response.status, detail: data?.detail },
               {
                  fallback: "We couldn't sign you in with Google. Please try again.",
                  authMessage: "Google sign-in could not be verified. Start the Google sign-in again.",
                  validationMessage: "Google sign-in could not be completed with that account response.",
                  rateLimitMessage: "Too many sign-in attempts were made in a short period. Wait a moment before trying again.",
                  serviceMessage: "Google sign-in is temporarily unavailable. Try again shortly.",
               },
            ));
         } catch (err) {
            console.error("Google Login error:", err);
            setError(
               err?.code === "SESSION_INITIALIZATION_FAILED"
                  ? err.message
                  : userFacingErrorMessage(err, {
                       fallback: "We couldn't sign you in with Google. Please try again.",
                       networkMessage: "TruthLens couldn't be reached after Google sign-in. Check your connection and try again.",
                       serviceMessage: "Google sign-in is temporarily unavailable. Try again shortly.",
                    }),
            );
         } finally {
            setIsSigningIn(false);
         }
      },
      onError: () => {
         setError("Google sign-in failed. Please try again.");
         console.error("Google Sign-In Error");
      },
   });

   if (loading || user) {
      return <AuthRouteLoader error={sessionRestoreError} onRetry={retrySessionRestore} />;
   }

   return (
      <>
         <AuthShell
            eyebrow="TruthLens Community"
            title="The internet deserves better evidence."
            description="Sign in to continue investigating claims, contributing evidence, and helping the community reach better conclusions."
            highlights={[
               "Review questionable information with AI-assisted analysis",
               "Contribute evidence to community investigations",
               "Build trust through meaningful participation",
            ]}
         >
            <div className="account-form">
               <div className="account-form__header">
                  <p className="account-form__eyebrow">Welcome back</p>
                  <h1 className="account-form__title">Sign in to your TruthLens account</h1>
               </div>

               <form
                  onSubmit={(e) => {
                     e.preventDefault();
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

                  <div className="account-field">
                     <label className="account-field__label" htmlFor="login-identifier">
                        Username or email
                     </label>

                     <Input
                        id="login-identifier"
                        type="text"
                        name="username"
                        density="comfortable"
                        surface="subtle"
                        leadingIcon={<Icons name="mail" size={18} aria-hidden="true" />}
                        placeholder="Enter your username or email"
                        value={formValues.username}
                        onChange={handleInputChange}
                        autoComplete="username"
                        disabled={isSigningIn}
                        aria-invalid={Boolean(fieldErrors.username)}
                        aria-describedby={fieldErrors.username ? "login-identifier-error" : undefined}
                        required
                     />
                     {fieldErrors.username && (
                        <p id="login-identifier-error" className="account-field__error" role="alert">
                           {fieldErrors.username}
                        </p>
                     )}
                  </div>

                  <div className="account-field account-field--text-toggle">
                     <div className="account-field__label-row">
                        <label className="account-field__label" htmlFor="login-password">
                           Password
                        </label>

                        <Link to="/forgot-password" className="account-forgot-link">
                           Forgot password?
                        </Link>
                     </div>

                     <Input
                        id="login-password"
                        type={showPassword ? "text" : "password"}
                        name="password"
                        density="comfortable"
                        surface="subtle"
                        leadingIcon={<Icons name="lock" size={18} aria-hidden="true" />}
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
                        placeholder="Enter your password"
                        value={formValues.password}
                        onChange={handleInputChange}
                        autoComplete="current-password"
                        disabled={isSigningIn}
                        aria-invalid={Boolean(fieldErrors.password)}
                        aria-describedby={fieldErrors.password ? "login-password-error" : undefined}
                        required
                     />
                     {fieldErrors.password && (
                        <p id="login-password-error" className="account-field__error" role="alert">
                           {fieldErrors.password}
                        </p>
                     )}
                  </div>

                  <div className="account-form__options">
                     <label className="account-remember">
                        <input
                           type="checkbox"
                           checked={formValues.remember_me}
                           onChange={handleCheckbox}
                           disabled={isSigningIn}
                        />
                        <span className="account-remember__control" aria-hidden="true">
                           <Icons name="check" size={13} />
                        </span>
                        <span>Remember me</span>
                     </label>
                  </div>

                  <Button
                     type="submit"
                     variant="primary"
                     density="comfortable"
                     loading={isSigningIn}
                     loadingLabel="Signing in…"
                     trailingIcon={<Icons name="arrow-right" size={18} aria-hidden="true" />}
                     fullWidth
                     disabled={isSigningIn}
                  >
                     Sign in
                  </Button>
               </form>

               <div className="account-form__prompt">
                  Don't have an account?{" "}
                  <Link to="/register" state={from ? { from } : undefined}>
                     Create Account
                  </Link>
               </div>

               <div className="account-form__divider">
                  <span>OR</span>
               </div>

               <button
                  type="button"
                  className="account-google-button"
                  ref={googleButtonRef}
                  onClick={() => { setShowGoogleNotice(true); window.requestAnimationFrame(() => googleNoticeRef.current?.focus()); }}
                  aria-expanded={showGoogleNotice}
                  disabled={isSigningIn}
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
               {showGoogleNotice && (
                  <section className="legal-google-notice" ref={googleNoticeRef} tabIndex={-1} aria-label="Before continuing with Google">
                     <p>Google shares account information with TruthLens to sign you in. If you are new to TruthLens, an account may be created. Review how your information is handled before continuing.</p>
                     <LegalPolicyLinks newTab />
                     <Button type="button" fullWidth disabled={isSigningIn} onClick={() => { setShowGoogleNotice(false); loginWithGoogle(); }}>Continue</Button>
                     <button type="button" className="legal-text-button" onClick={() => { setShowGoogleNotice(false); googleButtonRef.current?.focus(); }}>Cancel</button>
                  </section>
               )}
            </div>
         </AuthShell>
      </>
   );
}

export default LoginPage;
