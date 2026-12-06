import { useEffect, useState } from "react";
import { LANDING_PAGE_DEFAULTS } from "../components/landing/landingPageDefaults";
import { readLandingPageContent } from "../components/landing/landingPageContent";
import { EMPTY_MEDIA, readLandingPageMedia } from "../components/landing/landingPageMedia";
import LandingMediaImage from "../components/landing/LandingMediaImage";
import { resolveApiEndpoint } from "../utils/api";
import "./LandingPage.css";
import LogoImage from "../assets/truthlens_logo.png";
import { Link } from "react-router-dom";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
   Shield,
   ShieldCheck,
   Download,
   ArrowDown,
   Image,
   ScanSearch,
   Scissors,
   Search,
   SearchCheck,
   FileText,
   Zap,
   Users,
   BrainCircuit,
   BookOpenCheck,
   MessagesSquare,
   PanelsTopLeft,
   Scale,
   Target,
   Eye,
   UsersRound,
   ArrowRight,
} from "lucide-react";

export function LandingPageContent({ content = LANDING_PAGE_DEFAULTS, media = EMPTY_MEDIA, version = 0, draft = false }) {

   return (
      <div className="landing-page">
         {/* Hero Section */}
         <section className="hero-section">
            <div className="hero-container">
               {/* Hero Content */}
               <div className="hero-content">
                  <div className="hero-badge">
                     <Shield size={15} strokeWidth={2} aria-hidden="true" />
                     {content.hero.badge}
                  </div>

                  <h1 className="hero-title">
                     {content.hero.title}
                     <span className="hero-highlight">{content.hero.highlight}</span>
                  </h1>

                  <p className="hero-subtitle">
                     {content.hero.description}
                  </p>

                  {/* Primary Actions */}
                  <div className="hero-buttons">
                     <a
                        href="https://chromewebstore.google.com/detail/truthlens/dhkeknpnigghagekhdcpknbggfpbmkgo"
                        className="download-btn"
                        target="_blank"
                        rel="noopener noreferrer"
                     >
                        <Download size={18} strokeWidth={2} aria-hidden="true" />
                        {content.hero.primary_cta}
                     </a>

                     <a href="#how-it-works" className="demo-btn">
                        <ArrowDown size={18} strokeWidth={2} aria-hidden="true" />
                        {content.hero.secondary_cta}
                     </a>
                  </div>

                  {/* Product Capability Strip */}
                  <div className="hero-capabilities">
                     <div className="hero-capability">
                        <div className="capability-icon">
                           <svg
                              width="16"
                              height="16"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              aria-hidden="true"
                           >
                              <rect x="3" y="3" width="18" height="18" rx="2" />
                              <circle cx="8.5" cy="8.5" r="1.5" />
                              <polyline points="21 15 16 10 5 21" />
                           </svg>
                        </div>

                        <span>{content.hero.capabilities[0]}</span>
                     </div>

                     <div className="hero-capability">
                        <div className="capability-icon">
                           <svg
                              width="16"
                              height="16"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              aria-hidden="true"
                           >
                              <path d="M4 4h6v6H4z" />
                              <path d="M14 14h6v6h-6z" />
                              <path d="m14 4 6 6" />
                              <path d="M20 4v6h-6" />
                              <path d="m4 20 6-6" />
                              <path d="M4 14v6h6" />
                           </svg>
                        </div>

                        <span>{content.hero.capabilities[1]}</span>
                     </div>

                     <div className="hero-capability">
                        <div className="capability-icon">
                           <svg
                              width="16"
                              height="16"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              aria-hidden="true"
                           >
                              <circle cx="12" cy="12" r="9" />
                              <path d="M12 8v4l3 2" />
                           </svg>
                        </div>

                        <span>{content.hero.capabilities[2]}</span>
                     </div>
                  </div>
               </div>

               {/* Hero Product Visualization */}
               <div className="hero-visual">
                  <div className="hero-visual-glow"></div>
                  <LandingMediaImage slot="hero" media={media.hero} version={version} draft={draft}
                     fallback={<>


                  <div className="extension-window">
                     {/* Extension Header */}
                     <div className="extension-header">
                        <div className="extension-brand">
                           <img src={LogoImage} alt="" className="extension-logo" />

                           <span>TruthLens</span>
                        </div>

                        <div className="extension-status">
                           <span className="status-dot"></span>
                           Ready
                        </div>
                     </div>

                     {/* Extension Content */}
                     <div className="extension-body">
                        <div className="extension-intro">
                           <span className="extension-eyebrow">VERIFY IMAGE</span>

                           <h2>Check what you're seeing.</h2>

                           <p>Select a suspicious image or claim on the page to start an investigation.</p>
                        </div>

                        {/* Snipping Action */}
                        <div className="verification-card">
                           <div className="verification-icon">
                              <Image size={26} strokeWidth={1.8} aria-hidden="true" />
                           </div>

                           <div className="verification-copy">
                              <strong>Verify Image</strong>

                              <span>Draw a box around the claim</span>
                           </div>
                        </div>

                        <div className="extension-snip-button" aria-hidden="true">
                           <Scissors size={17} strokeWidth={2} aria-hidden="true" />
                           Start Snipping
                        </div>

                        {/* Other Extension Capabilities */}
                        <div className="extension-tools">
                           <div className="extension-tool">
                              <span className="tool-icon">
                                 <Search size={15} strokeWidth={2} aria-hidden="true" />
                              </span>

                              <span>Analyze URL</span>

                              <span className="tool-arrow">→</span>
                           </div>

                           <div className="extension-tool">
                              <span className="tool-icon">
                                 <FileText size={15} strokeWidth={2} aria-hidden="true" />
                              </span>

                              <span>Upload File</span>

                              <span className="tool-arrow">→</span>
                           </div>

                           <div className="extension-tool">
                              <span className="tool-icon">
                                 <ScanSearch size={15} strokeWidth={2} aria-hidden="true" />
                              </span>

                              <span>Deepfake Detection</span>

                              <span className="tool-arrow">→</span>
                           </div>
                        </div>
                     </div>

                     {/* Extension Footer */}
                     <div className="extension-footer">
                        <span>TruthLens browser extension</span>

                        <span>AI-assisted verification</span>
                     </div>
                  </div>

                  {/* Decorative Floating Element */}
                  <div className="hero-floating-note">
                     <span className="floating-note-icon">✓</span>

                     <div>
                        <strong>{content.hero.note_title}</strong>
                        <span>{content.hero.note_description}</span>
                     </div>
                  </div>
                  </>} />
               </div>
            </div>
         </section>

         {/* Features Section */}
         <section id="features" className="features-section">
            <div className="features-container">
               <div className="features-header">
                  <span className="section-label">{content.features.label}</span>

                  <h2 className="features-title">{content.features.title}</h2>

                  <p className="features-description">
                     {content.features.description}
                  </p>
               </div>

               <div className="features-grid">
                  {/* Claim Analysis */}
                  <article className="feature-card">
                     <div className="feature-card-header">
                        <div className="feature-icon">
                           <BrainCircuit size={27} strokeWidth={1.8} aria-hidden="true" />
                        </div>

                        <span className="feature-index">01</span>
                     </div>

                     <h3 className="feature-title">{content.features.cards[0].title}</h3>

                     <p className="feature-description">
                        {content.features.cards[0].description}
                     </p>

                     <div className="feature-meta">
                        <span>{content.features.cards[0].tags[0]}</span>
                        <span>{content.features.cards[0].tags[1]}</span>
                        <span>{content.features.cards[0].tags[2]}</span>
                     </div>
                  </article>

                  {/* Evidence */}
                  <article className="feature-card">
                     <div className="feature-card-header">
                        <div className="feature-icon">
                           <BookOpenCheck size={27} strokeWidth={1.8} aria-hidden="true" />
                        </div>

                        <span className="feature-index">02</span>
                     </div>

                     <h3 className="feature-title">{content.features.cards[1].title}</h3>

                     <p className="feature-description">
                        {content.features.cards[1].description}
                     </p>

                     <div className="feature-meta">
                        <span>{content.features.cards[1].tags[0]}</span>
                        <span>{content.features.cards[1].tags[1]}</span>
                        <span>{content.features.cards[1].tags[2]}</span>
                     </div>
                  </article>

                  {/* Community */}
                  <article className="feature-card">
                     <div className="feature-card-header">
                        <div className="feature-icon">
                           <MessagesSquare size={27} strokeWidth={1.8} aria-hidden="true" />
                        </div>

                        <span className="feature-index">03</span>
                     </div>

                     <h3 className="feature-title">{content.features.cards[2].title}</h3>

                     <p className="feature-description">
                        {content.features.cards[2].description}
                     </p>

                     <div className="feature-meta">
                        <span>{content.features.cards[2].tags[0]}</span>
                        <span>{content.features.cards[2].tags[1]}</span>
                        <span>{content.features.cards[2].tags[2]}</span>
                     </div>
                  </article>

                  {/* Extension */}
                  <article className="feature-card feature-card-highlight">
                     <div className="feature-card-header">
                        <div className="feature-icon">
                           <PanelsTopLeft size={27} strokeWidth={1.8} aria-hidden="true" />
                        </div>

                        <span className="feature-index">04</span>
                     </div>

                     <h3 className="feature-title">{content.features.cards[3].title}</h3>

                     <p className="feature-description">
                        {content.features.cards[3].description}
                     </p>

                     <div className="feature-meta">
                        <span>{content.features.cards[3].tags[0]}</span>
                        <span>{content.features.cards[3].tags[1]}</span>
                        <span>{content.features.cards[3].tags[2]}</span>
                     </div>
                  </article>
               </div>
            </div>
         </section>

         {content.showcase.enabled && media.showcase && (
            <section className="landing-showcase" id="showcase">
               <div className={"landing-showcase__inner" + (content.showcase.image_position === "RIGHT" ? " landing-showcase__inner--right" : "")}>
                  <div className="landing-showcase__media">
                     <LandingMediaImage slot="showcase" media={media.showcase} version={version} draft={draft}
                        fallback={<div className="landing-media-placeholder">Image unavailable</div>} />
                  </div>
                  <div className="landing-showcase__copy">
                     <span className="section-label">{content.showcase.label}</span>
                     <h2 className="section-title">{content.showcase.title}</h2>
                     <p>{content.showcase.description}</p>
                     <a href="#how-it-works" className="landing-showcase__cta">{content.showcase.primary_cta}<ArrowRight size={17} aria-hidden="true" /></a>
                  </div>
               </div>
            </section>
         )}

         {/* How It Works Section */}
         <section id="how-it-works" className="how-it-works">
            <div className="section-header">
               <span className="section-label">{content.how_it_works.label}</span>

               <h2 className="section-title">{content.how_it_works.title}</h2>

               <p className="section-description">
                  {content.how_it_works.description}
               </p>
            </div>

            <div className="steps-grid">
               {/* Step 1 */}
               <article className="step-card">
                  <div className="step-icon-wrapper">
                     <Scissors size={28} strokeWidth={1.8} aria-hidden="true" />
                  </div>

                  <span className="step-number">{content.how_it_works.steps[0].label}</span>

                  <h3 className="step-title">{content.how_it_works.steps[0].title}</h3>

                  <p className="step-desc">
                     {content.how_it_works.steps[0].description}
                  </p>
               </article>

               {/* Step 2 */}
               <article className="step-card">
                  <div className="step-icon-wrapper">
                     <Zap size={28} strokeWidth={1.8} aria-hidden="true" />
                  </div>

                  <span className="step-number">{content.how_it_works.steps[1].label}</span>

                  <h3 className="step-title">{content.how_it_works.steps[1].title}</h3>

                  <p className="step-desc">
                     {content.how_it_works.steps[1].description}
                  </p>
               </article>

               {/* Step 3 */}
               <article className="step-card">
                  <div className="step-icon-wrapper">
                     <Users size={28} strokeWidth={1.8} aria-hidden="true" />
                  </div>

                  <span className="step-number">{content.how_it_works.steps[2].label}</span>

                  <h3 className="step-title">{content.how_it_works.steps[2].title}</h3>

                  <p className="step-desc">
                     {content.how_it_works.steps[2].description}
                  </p>
               </article>
            </div>
         </section>

         {/* Trust & Transparency Section */}
         <section id="trust" className="trust-section">
            <div className="trust-container">
               {/* Section Introduction */}
               <div className="trust-intro">
                  <span className="section-label">{content.trust.label}</span>

                  <h2 className="trust-title">{content.trust.title}</h2>

                  <p className="trust-description">
                     {content.trust.description}
                  </p>

                  <div className="trust-principle">
                     <ShieldCheck size={20} strokeWidth={1.8} aria-hidden="true" />

                     <p>
                        {content.trust.principle}
                     </p>
                  </div>

                  <div className="trust-partner-actions">
                     <Link to="/partners" className="trust-partners-link">
                        {content.trust.partners_cta}
                        <ArrowRight size={17} strokeWidth={2} aria-hidden="true" />
                     </Link>
                     <Link to="/partners/apply" className="trust-partners-link trust-partners-link--secondary">
                        {content.trust.apply_cta}
                        <ArrowRight size={17} strokeWidth={2} aria-hidden="true" />
                     </Link>
                  </div>
               </div>

               {/* Transparency Principles */}
               <div className="trust-grid">
                  {/* Evidence */}
                  <article className="trust-card">
                     <div className="trust-card-icon">
                        <SearchCheck size={25} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div className="trust-card-content">
                        <span className="trust-card-label">{content.trust.cards[0].label}</span>

                        <h3>{content.trust.cards[0].title}</h3>

                        <p>
                           {content.trust.cards[0].description}
                        </p>
                     </div>
                  </article>

                  {/* Explainability */}
                  <article className="trust-card">
                     <div className="trust-card-icon">
                        <BrainCircuit size={25} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div className="trust-card-content">
                        <span className="trust-card-label">{content.trust.cards[1].label}</span>

                        <h3>{content.trust.cards[1].title}</h3>

                        <p>
                           {content.trust.cards[1].description}
                        </p>
                     </div>
                  </article>

                  {/* Community */}
                  <article className="trust-card">
                     <div className="trust-card-icon">
                        <MessagesSquare size={25} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div className="trust-card-content">
                        <span className="trust-card-label">{content.trust.cards[2].label}</span>

                        <h3>{content.trust.cards[2].title}</h3>

                        <p>
                           {content.trust.cards[2].description}
                        </p>
                     </div>
                  </article>

                  {/* Moderation */}
                  <article className="trust-card">
                     <div className="trust-card-icon">
                        <Scale size={25} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div className="trust-card-content">
                        <span className="trust-card-label">{content.trust.cards[3].label}</span>

                        <h3>{content.trust.cards[3].title}</h3>

                        <p>
                           {content.trust.cards[3].description}
                        </p>
                     </div>
                  </article>
               </div>
            </div>
         </section>

         {/* About / Mission Section */}
         <section id="about" className="about-section">
            <div className="about-container">
               {/* Mission Content */}
               <div className="about-content">
                  <span className="section-label">{content.mission.label}</span>

                  <h2 className="about-title">{content.mission.title}</h2>

                  <p className="about-lead">
                     {content.mission.lead}
                  </p>

                  <p className="about-description">
                     {content.mission.description}
                  </p>
               </div>

               {/* Mission Principles */}
               <div className="about-principles">
                  <div className="about-principle">
                     <div className="about-principle-icon">
                        <Eye size={24} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div>
                        <span className="about-principle-label">{content.mission.principles[0].label}</span>

                        <h3>{content.mission.principles[0].title}</h3>

                        <p>
                           {content.mission.principles[0].description}
                        </p>
                     </div>
                  </div>

                  <div className="about-principle">
                     <div className="about-principle-icon">
                        <Target size={24} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div>
                        <span className="about-principle-label">{content.mission.principles[1].label}</span>

                        <h3>{content.mission.principles[1].title}</h3>

                        <p>
                           {content.mission.principles[1].description}
                        </p>
                     </div>
                  </div>

                  <div className="about-principle">
                     <div className="about-principle-icon">
                        <UsersRound size={24} strokeWidth={1.8} aria-hidden="true" />
                     </div>

                     <div>
                        <span className="about-principle-label">{content.mission.principles[2].label}</span>

                        <h3>{content.mission.principles[2].title}</h3>

                        <p>
                           {content.mission.principles[2].description}
                        </p>
                     </div>
                  </div>
               </div>
            </div>

            {/* Mission Statement */}
            <div className="about-statement">
               <div className="about-statement-inner">
                  <span>{content.mission.statement}</span>

                  <strong>{content.mission.statement_highlight}</strong>
               </div>
            </div>
         </section>

         {/* Final CTA Section */}
         <section className="final-cta">
            <div className="final-cta-container">
               <div className="final-cta-content">
                  <span className="final-cta-label">{content.final_cta.label}</span>

                  <h2 className="final-cta-title">
                     {content.final_cta.title}
                     <span>{content.final_cta.highlight}</span>
                  </h2>

                  <p className="final-cta-description">
                     {content.final_cta.description}
                  </p>

                  <div className="final-cta-actions">
                     <a
                        href="https://chromewebstore.google.com/detail/truthlens/dhkeknpnigghagekhdcpknbggfpbmkgo"
                        className="final-cta-primary"
                        target="_blank"
                        rel="noopener noreferrer"
                     >
                        <Download size={18} strokeWidth={2} aria-hidden="true" />
                        {content.final_cta.primary_cta}
                     </a>

                     <Link to="/register" className="final-cta-secondary">
                        {content.final_cta.secondary_cta}
                        <ArrowRight size={18} strokeWidth={2} aria-hidden="true" />
                     </Link>
                  </div>

                  <div className="final-cta-note">
                     <ShieldCheck size={16} strokeWidth={1.8} aria-hidden="true" />

                     <span>{content.final_cta.note}</span>
                  </div>
               </div>
            </div>
         </section>
      </div>
   );
}

export default function LandingPage() {
   useDocumentTitle("TruthLens — AI-Assisted Media Verification");
   const [published, setPublished] = useState({ content: LANDING_PAGE_DEFAULTS, media: EMPTY_MEDIA, version: 0 });

   useEffect(() => {
      const controller = new AbortController();
      fetch(resolveApiEndpoint("PUBLIC_LANDING_PAGE"), {
         signal: controller.signal,
         credentials: "omit",
         cache: "no-store",
      })
         .then((response) => {
            if (!response.ok) throw new Error("Landing Page content unavailable");
            return response.json();
         })
         .then((payload) => {
            const content = readLandingPageContent(payload);
            const media = readLandingPageMedia(payload?.media);
            if (!controller.signal.aborted && content && media && Number.isInteger(payload.version) && payload.version >= 0) {
               setPublished({ content, media, version: payload.version });
            }
         })
         .catch(() => {
            // The built-in content stays visible even if the API is offline.
         });
      return () => controller.abort();
   }, []);

   return <LandingPageContent {...published} />;
}
