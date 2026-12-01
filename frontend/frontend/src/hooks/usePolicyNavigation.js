import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { activePolicySection, normalizePolicyHash } from "../utils/communityGovernanceNavigation";

export default function usePolicyNavigation(ready, identity) {
   const { hash } = useLocation();
   const articleRef = useRef(null);
   const pinned = useRef(null);
   const [activeSection, setActiveSection] = useState("");
   useEffect(() => {
      if (!ready) return;
      pinned.current = null;
      const frame = window.requestAnimationFrame(() => {
         const sections = Array.from(articleRef.current?.querySelectorAll("section[id]") || []);
         const target = sections.find((section) => section.id === normalizePolicyHash(hash));
         if (target) {
            target.scrollIntoView({ block: "start", behavior: "instant" });
            target.focus({ preventScroll: true });
            pinned.current = { id: target.id, y: window.scrollY };
            setActiveSection(target.id);
         } else if (!hash) {
            window.scrollTo({ top: 0, left: 0, behavior: "instant" });
            setActiveSection(sections[0]?.id || "");
         }
      });
      return () => window.cancelAnimationFrame(frame);
   }, [ready, identity, hash]);

   useEffect(() => {
      if (!ready) return;
      let frame = 0;
      const update = () => {
         frame = 0;
         const sections = Array.from(articleRef.current?.querySelectorAll("section[id]") || []);
         if (pinned.current && Math.abs(window.scrollY - pinned.current.y) <= 1) {
            setActiveSection(pinned.current.id);
            return;
         }
         pinned.current = null;
         setActiveSection(activePolicySection(sections.map((section) => ({ id: section.id, top: section.getBoundingClientRect().top })), 120, window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 8));
      };
      const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
      const resize = () => { pinned.current = null; schedule(); };
      schedule();
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("resize", resize);
      return () => {
         window.removeEventListener("scroll", schedule);
         window.removeEventListener("resize", resize);
         window.cancelAnimationFrame(frame);
      };
   }, [ready, identity, hash]);

   const setArticleNode = useCallback((node) => {
      articleRef.current = node;
   }, []);

   const onSectionClick = (id) => {
      // A second click on an unchanged hash must still navigate.
      if (normalizePolicyHash(hash) !== id) return;
      const target = Array.from(articleRef.current?.querySelectorAll("section[id]") || []).find((section) => section.id === id);
      if (target) {
         target.scrollIntoView({ block: "start", behavior: "instant" });
         target.focus({ preventScroll: true });
         pinned.current = { id, y: window.scrollY };
         setActiveSection(id);
      }
   };
   return { setArticleNode, activeSection, onSectionClick };
}
