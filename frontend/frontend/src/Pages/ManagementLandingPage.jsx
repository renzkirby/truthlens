import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { ManagementConfirmDialog, ManagementFeedback, ManagementPageHeader, ManagementRequestState } from "../components/management/ManagementUi";
import Button from "../components/ui/Button";
import Input from "../components/ui/Input";
import Textarea from "../components/ui/Textarea";
import Icons from "../components/Icons";
import { useAuth } from "../hooks/useAuth";
import { useManagementRequest } from "../hooks/useManagementRequest";
import { resolveApiEndpoint } from "../utils/api";
import { formatManagementDate } from "../utils/management";
import { userFacingErrorMessage } from "../utils/userFacingError";
import { LANDING_PAGE_DEFAULTS } from "../components/landing/landingPageDefaults";
import {
   LANDING_PAGE_SECTIONS,
   landingPageContentMatches,
   landingPageFieldLabel,
   landingPageFieldLimit,
   landingPageFieldPath,
   readLandingPageManagement,
   replaceLandingPageField,
   restoreLandingPageDefaults,
   validateLandingPageDraft,
} from "../components/landing/landingPageContent";
import "./ManagementLandingPage.css";

const EDITOR_PATH = "/management/content/landing-page";
const SECTION_DESCRIPTIONS = {
   hero: "The first message, main actions, capabilities, and supporting note visitors see.",
   features: "Introduce the four main verification features and their supporting labels.",
   how_it_works: "Explain the three steps of the verification workflow.",
   trust: "Describe evidence, transparency, human review, and partnerships.",
   mission: "Explain the purpose and guiding principles of TruthLens.",
   final_cta: "Invite visitors to install the extension or join the community.",
};
const GROUP_NAMES = { cards: "Card", steps: "Step", principles: "Principle" };

function ContentFields({ template, value, path, errors, onChange }) {
   if (Array.isArray(template)) {
      const key = path.at(-1);
      const group = GROUP_NAMES[key];
      return (
         <div className="landing-content-editor__group">
            {template.map((item, index) => (
               group ? (
                  <fieldset key={index} className="landing-content-editor__card">
                     <legend>{group} {index + 1}</legend>
                     <ContentFields template={item} value={value[index]} path={[...path, index]} errors={errors} onChange={onChange} />
                  </fieldset>
               ) : (
                  <ContentFields key={index} template={item} value={value[index]} path={[...path, index]} errors={errors} onChange={onChange} />
               )
            ))}
         </div>
      );
   }
   if (typeof template === "object") {
      return (
         <div className="landing-content-editor__fields">
            {Object.entries(template).map(([key, item]) => (
               <ContentFields key={key} template={item} value={value[key]} path={[...path, key]} errors={errors} onChange={onChange} />
            ))}
         </div>
      );
   }

   const key = path.at(-1);
   const field = landingPageFieldPath(path);
   const limit = landingPageFieldLimit(field);
   const label = typeof key === "number"
      ? landingPageFieldLabel(path.at(-2)) + " " + (key + 1)
      : landingPageFieldLabel(key);
   const error = errors[field];
   const id = "landing-field-" + path.join("-");
   const InputComponent = limit > 180 ? Textarea : Input;
   return (
      <div className="landing-content-editor__field">
         <label htmlFor={id}>{label}</label>
         <InputComponent
            id={id}
            value={value}
            onChange={(event) => onChange(path, event.target.value)}
            invalid={Boolean(error)}
            aria-describedby={id + "-hint"}
            {...(limit > 180 ? { rows: 4 } : {})}
         />
         <div className="landing-content-editor__hint" id={id + "-hint"}>
            {error ? <span className="landing-content-editor__error">{error}</span> : <span>Plain text</span>}
            <span>{[...value].length} / {limit}</span>
         </div>
      </div>
   );
}

function ContentPageHeader({ restoreAction }) {
   return (
      <ManagementPageHeader
         title="Landing Page"
         subtitle="Manage the text and publishing lifecycle of the public Landing Page."
         actions={
            <div className="landing-content-editor__header-actions">
               <Link className="management-inline-link" to="/landing" target="_blank" rel="noopener noreferrer">
                  View public page <Icons name="external-link" size={16} />
               </Link>
               {restoreAction}
            </div>
         }
      />
   );
}

function LandingPageEditor({ initialState, onReload }) {
   const { authFetch } = useAuth();
   const [server, setServer] = useState(initialState);
   const [draft, setDraft] = useState(initialState.draft);
   const [section, setSection] = useState("hero");
   const [errors, setErrors] = useState({});
   const [feedback, setFeedback] = useState("");
   const [error, setError] = useState("");
   const [busy, setBusy] = useState("");
   const [conflict, setConflict] = useState(false);
   const [confirm, setConfirm] = useState("");
   const dirty = !landingPageContentMatches(draft, server.draft);
   const publishable = server.has_unpublished_changes || server.published.version === 0;
   const allDefaults = landingPageContentMatches(draft, LANDING_PAGE_DEFAULTS);
   const sectionDefaults = landingPageContentMatches(draft[section], LANDING_PAGE_DEFAULTS[section]);

   useEffect(() => {
      if (!dirty && !busy) return undefined;
      const handleBeforeUnload = (event) => {
         event.preventDefault();
         event.returnValue = "";
      };
      window.addEventListener("beforeunload", handleBeforeUnload);
      return () => window.removeEventListener("beforeunload", handleBeforeUnload);
   }, [dirty, busy]);

   const updateField = (path, value) => {
      setDraft((current) => replaceLandingPageField(current, path, value));
      setErrors((current) => {
         const next = { ...current };
         delete next[landingPageFieldPath(path)];
         return next;
      });
      setFeedback("");
      if (!conflict) setError("");
   };

   const mutate = async (operation) => {
      if (busy || conflict) return;
      const isPublish = operation === "publish";
      if (isPublish && (dirty || !publishable)) return;

      const checked = validateLandingPageDraft(draft);
      if (!checked.valid) {
         setErrors(checked.errors);
         const firstError = Object.keys(checked.errors)[0];
         const firstSection = LANDING_PAGE_SECTIONS.find(([key]) => firstError.startsWith("content." + key));
         if (firstSection) setSection(firstSection[0]);
         setError("Review the highlighted fields before saving the draft.");
         return;
      }

      setBusy(operation);
      setErrors({});
      setError("");
      setFeedback("");
      setConfirm("");
      try {
         const endpoint = resolveApiEndpoint(isPublish ? "MANAGEMENT_LANDING_PAGE_PUBLISH" : "MANAGEMENT_LANDING_PAGE");
         const body = { expected_generation: server.generation, ...(isPublish ? {} : { content: checked.content }) };
         const response = await authFetch(endpoint, {
            method: isPublish ? "POST" : "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
         });
         const next = readLandingPageManagement(response);
         if (!next) {
            setConflict(true);
            setError("The server returned an unsupported content version. Reload to check whether the action succeeded.");
            return;
         }
         setServer(next);
         setDraft(next.draft);
         setFeedback(isPublish
            ? "Landing Page version " + next.published.version + " is now published."
            : "Draft saved. The public Landing Page has not changed.");
      } catch (requestError) {
         if (requestError?.status === 409) setConflict(true);
         setError(userFacingErrorMessage(requestError, {
            fallback: "The content could not be updated. Try again.",
            validationMessage: "Review the draft content and try again.",
         }));
      } finally {
         setBusy("");
      }
   };

   const discard = () => {
      setDraft(server.draft);
      setErrors({});
      setError("");
      setFeedback("");
      setConfirm("");
   };

   const sectionLabel = LANDING_PAGE_SECTIONS.find(([key]) => key === section)?.[1];
   const restoreDefaults = (targetSection = null) => {
      if (busy || conflict) return;
      const next = restoreLandingPageDefaults(draft, targetSection);
      const nextErrors = targetSection === null ? {} : Object.fromEntries(
         Object.entries(errors).filter(([field]) =>
            field !== "content." + targetSection && !field.startsWith("content." + targetSection + ".")),
      );
      setDraft(next);
      setErrors(nextErrors);
      setError(Object.keys(nextErrors).length ? "Review the highlighted fields before saving the draft." : "");
      const scope = targetSection === null ? "All Landing Page defaults" : sectionLabel + " defaults";
      setFeedback(scope + " restored." + (
         landingPageContentMatches(next, server.draft)
            ? " The editor now matches the saved draft."
            : " Save your draft to keep these changes."
      ) + " Public content has not changed.");
      setConfirm("");
   };

   const dialogCopy = {
      publish: {
         title: "Publish Landing Page?",
         description: "The saved draft will become the public Landing Page. The previous published version will remain in the revision history.",
         label: "Publish Landing Page",
      },
      reload: {
         title: "Reload the server draft?",
         description: "Unsaved local changes will be lost. The latest saved draft will be loaded from the server.",
         label: "Reload draft",
      },
      discard: {
         title: "Discard unsaved edits?",
         description: "Your unsaved edits will be lost. The last saved draft will remain unchanged.",
         label: "Discard edits",
      },
      "restore-all": {
         title: "Restore all Landing Page defaults?",
         description: "All editable sections will be replaced with their original TruthLens content. This affects the editor only; your saved draft and public page remain unchanged until you save and publish.",
         label: "Restore all defaults",
      },
      "restore-section": {
         title: "Restore " + sectionLabel + " defaults?",
         description: "This section will be replaced with its original TruthLens content. Other sections will remain unchanged. Your saved draft and public page remain unchanged until you save and publish.",
         label: "Restore section defaults",
      },
   }[confirm];

   return (
      <>
      <ContentPageHeader restoreAction={
         <Button variant="secondary" leadingIcon={<Icons name="refresh-cw" size={17} />}
            disabled={allDefaults || Boolean(busy) || conflict}
            onClick={() => setConfirm("restore-all")}>
            Restore all defaults
         </Button>
      } />
      <div className="landing-content-editor">
         <div className="landing-content-editor__status" aria-label="Content status">
            <article>
               <span>Public version</span>
               <strong>{server.published.version ? "Version " + server.published.version : "Built-in defaults"}</strong>
               <small>{server.published.published_at
                  ? formatManagementDate(server.published.published_at) + (server.published.published_by ? " · @" + server.published.published_by : "")
                  : "No CMS version published yet"}</small>
            </article>
            <article>
               <span>Draft</span>
               <strong>{dirty ? "Unsaved changes" : server.has_unpublished_changes ? "Saved, not published" : "Matches public content"}</strong>
               <small>{server.updated_at
                  ? formatManagementDate(server.updated_at) + (server.updated_by ? " · @" + server.updated_by : "")
                  : "No draft changes recorded yet"}</small>
            </article>
         </div>
         <aside className="management-boundary-note">
            <Icons name="info" size={20} />
            <div>
               <strong>Changes stay private until you publish</strong>
               <p>Manage copy within the existing page design. Save a draft, preview it, and publish when it is ready. Navigation destinations and the product illustration remain fixed.</p>
            </div>
         </aside>
         <ManagementFeedback>{feedback}</ManagementFeedback>
         <ManagementFeedback tone="error">{error}</ManagementFeedback>
         {conflict && (
            <div className="landing-content-editor__conflict">
               <p>Your local edits have been retained. Reloading will replace them with the current server draft.</p>
               <Button variant="secondary" onClick={() => setConfirm("reload")} disabled={Boolean(busy)}>Reload latest draft</Button>
            </div>
         )}
         <div className="landing-content-editor__layout">
            <nav className="landing-content-editor__nav" aria-label="Landing Page sections">
               {LANDING_PAGE_SECTIONS.map(([key, label]) => {
                  const hasErrors = Object.keys(errors).some((field) => field.startsWith("content." + key + "."));
                  const changed = !landingPageContentMatches(draft[key], server.draft[key]);
                  return (
                     <button type="button" key={key} aria-current={section === key ? "true" : undefined}
                        className={section === key ? "is-selected" : ""}
                        onClick={() => setSection(key)}>
                        <span>{label}</span>
                        {hasErrors ? <span className="landing-content-editor__error">Review</span> : changed ? <small>Edited</small> : null}
                     </button>
                  );
               })}
            </nav>
            <section className="landing-content-editor__section" aria-labelledby="landing-content-section-heading">
               <div className="management-section__heading landing-content-editor__section-heading">
                  <div>
                     <h2 id="landing-content-section-heading">{sectionLabel}</h2>
                     <p>{SECTION_DESCRIPTIONS[section]}</p>
                  </div>
                  <Button variant="secondary" density="compact" leadingIcon={<Icons name="refresh-cw" size={16} />}
                     disabled={sectionDefaults || Boolean(busy) || conflict}
                     onClick={() => setConfirm("restore-section")}>
                     Restore section defaults
                  </Button>
               </div>
               <fieldset className="landing-content-editor__fieldset" disabled={Boolean(busy) || conflict}>
                  <ContentFields template={LANDING_PAGE_DEFAULTS[section]} value={draft[section]}
                     path={[section]} errors={errors} onChange={updateField} />
               </fieldset>
            </section>
         </div>
         <div className="landing-content-editor__actions">
            <div>
               <strong>{dirty ? "Unsaved edits" : "Draft saved"}</strong>
               <p>{dirty ? "Save your edits before previewing or publishing." : "Preview the saved draft before making it public."}</p>
            </div>
            <div className="landing-content-editor__buttons">
               <Button variant="ghost" disabled={!dirty || Boolean(busy) || conflict} onClick={() => setConfirm("discard")}>Discard edits</Button>
               <Button variant="secondary" disabled={!dirty || Boolean(busy) || conflict} loading={busy === "save"} loadingLabel="Saving…" onClick={() => mutate("save")}>Save draft</Button>
               {dirty || busy || conflict ? (
                  <Button variant="secondary" disabled>Preview draft</Button>
               ) : (
                  <Link className="tl-button tl-button--secondary tl-button--standard landing-content-editor__preview-link" to={EDITOR_PATH + "/preview?generation=" + server.generation}>
                     <Icons name="eye" size={18} /><span>Preview draft</span>
                  </Link>
               )}
               <Button disabled={dirty || !publishable || Boolean(busy) || conflict} loading={busy === "publish"} loadingLabel="Publishing…" onClick={() => setConfirm("publish")}>Publish</Button>
            </div>
         </div>
         <ManagementConfirmDialog
            open={Boolean(confirm)}
            title={dialogCopy?.title}
            description={dialogCopy?.description}
            confirmLabel={dialogCopy?.label}
            confirmVariant={["publish", "restore-all", "restore-section"].includes(confirm) ? "primary" : "destructive"}
            onClose={() => setConfirm("")}
            onConfirm={() => {
               if (confirm === "publish") mutate("publish");
               else if (confirm === "reload") onReload();
               else if (confirm === "restore-all") restoreDefaults();
               else if (confirm === "restore-section") restoreDefaults(section);
               else if (confirm === "discard") discard();
            }}
         />
      </div>
      </>
   );
}

export default function ManagementLandingPage() {
   const request = useManagementRequest(resolveApiEndpoint("MANAGEMENT_LANDING_PAGE"));
   const payload = readLandingPageManagement(request.data);
   const error = request.error || (!request.loading && !payload ? "The Landing Page content format is not supported. Reload or contact the platform operator." : "");
   return (
      <div className="management-page">
         {(request.loading || error || !payload) && <ContentPageHeader />}
         <ManagementRequestState loading={request.loading} error={error} onRetry={request.retry}>
            {payload && <LandingPageEditor initialState={payload} onReload={request.retry} />}
         </ManagementRequestState>
      </div>
   );
}
