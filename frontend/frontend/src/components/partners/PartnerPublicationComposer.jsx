import { useEffect, useRef, useState } from "react";
import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { userFacingErrorMessage, userFacingFieldError } from "../../utils/userFacingError";
import { buildApiUrl } from "../../utils/api";
import { publicationEditorFields, publicationContentPayload, publicationImageIssue, publicationLabel } from "../../utils/partnerPublishing";
import { richTextToPlain, plainTextToRichText } from "../richtext/documentUtils";
import RichTextEditor from "../richtext/RichTextEditor";
import RichTextRenderer from "../richtext/RichTextRenderer";
import Button from "../ui/Button";

const CATEGORIES = [["","No category"],["GENERAL","General"],["MEDIA_LITERACY","Media literacy"],["ANNOUNCEMENT","Announcement"],["ADVISORY","Advisory"],["WARNING","Warning"],["EVENT","Event"]];

function ImagePreview({ source, privateImage, file, alt }) {
   const { authFetch } = useAuth();
   const [preview,setPreview] = useState(null);
   const [error,setError] = useState("");
   useEffect(() => {
      let live = true, objectUrl;
      setPreview(null); setError("");
      if (file) {
         objectUrl = URL.createObjectURL(file); setPreview(objectUrl);
      } else if (source && privateImage) {
         authFetch(source,{responseType:"blob"}).then(blob=>{
            if (!live) return;
            if (!(blob instanceof Blob) || blob.type !== "image/png") throw new Error("Invalid image");
            objectUrl = URL.createObjectURL(blob); setPreview(objectUrl);
         }).catch(()=>{if(live)setError("Image preview unavailable.");});
      } else if (source) setPreview(source);
      return ()=>{live=false;if(objectUrl)URL.revokeObjectURL(objectUrl);};
   },[authFetch,source,privateImage,file]);
   return <>{preview && <img className="partner-post-image" src={preview} alt={alt || "Selected publication image"} onError={()=>setError("Image preview unavailable.")}/>}
      {error && <p role="status">{error}</p>}</>;
}

function errorMessage(error) {
   for (const field of ["body_rich","title","original_source_url","original_published_at","republication_mode","rights_confirmed","image","image_alt","image_credit","image_rights_confirmed"]) {
      const message = userFacingFieldError(error,field);
      if (message) return message;
   }
   return userFacingErrorMessage(error,{fallback:"We couldn't complete your changes. Try again.",conflictMessage:"This publication changed while you were working. Reload the latest version before continuing."});
}

export default function PartnerPublicationComposer({organization,initialPost,endpoint,canCreate,publicAvailable,onClose,onSaved,onReload}) {
   const { authFetch } = useAuth();
   const { addToast } = useNotification();
   const [saved,setSaved] = useState(initialPost);
   const [fields,setFields] = useState(()=>publicationEditorFields(initialPost || {}));
   const [baseline,setBaseline] = useState(()=>publicationContentPayload(publicationEditorFields(initialPost || {})));
   const [rights,setRights] = useState(false);
   const [imageFile,setImageFile] = useState(null);
   const [imageRemove,setImageRemove] = useState(false);
   const [imageAlt,setImageAlt] = useState(initialPost?.image_alt || "");
   const [imageCredit,setImageCredit] = useState(initialPost?.image_credit || "");
   const [imageRights,setImageRights] = useState(false);
   const [busy,setBusy] = useState(false);
   const [error,setError] = useState("");
   const [conflict,setConflict] = useState(false);
   const [status,setStatus] = useState("");
   const actionRef = useRef(false);
   const fileRef = useRef(null);
   const errorRef = useRef(null);
   const article = fields.content_type === "ARTICLE";
   const republished = article && fields.article_origin === "REPUBLISHED";
   const published = !!saved?.published_at;
   const editable = canCreate && (!saved || saved.can_edit === true);
   const canPublish = !published && editable && publicAvailable && (!saved || saved.can_publish);
   const contentChanged = JSON.stringify(publicationContentPayload(fields)) !== JSON.stringify(baseline);
   const dirty = contentChanged || !!imageFile || imageRemove || (!saved && article);
   const kind = publicationLabel(fields);
   const imageHidden = published && (!publicAvailable || saved.state !== "PUBLISHED");
   const source = saved?.has_image && !imageRemove && !imageFile && !imageHidden
      ? published ? buildApiUrl(`partner-posts/${saved.id}/image/?revision=${saved.revision}`) : endpoint + `${saved.id}/image/?revision=${saved.revision}`
      : null;

   useEffect(()=>{
      if(!dirty && !busy) return;
      const warn = event=>{event.preventDefault();event.returnValue="";};
      const guard = event=>{
         const anchor=event.target.closest?.("a[href]");
         if(!anchor || anchor.target==="_blank" || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
         if(busy || !window.confirm("Leave this page? Unsaved changes will be lost.")){event.preventDefault();event.stopPropagation();}
      };
      window.addEventListener("beforeunload",warn);
      document.addEventListener("click",guard,true);
      return ()=>{window.removeEventListener("beforeunload",warn);document.removeEventListener("click",guard,true);};
   },[dirty,busy]);
   useEffect(()=>{if(error)errorRef.current?.focus();},[error]);

   function update(name,value) {
      setFields(previous=>({...previous,[name]:value}));
      setStatus("");
   }
   function chooseType(value) {
      if(saved || value===fields.content_type) return;
      if(value==="POST" && fields.content_type==="ARTICLE" && (fields.body_rich || fields.title || fields.byline || fields.article_origin==="REPUBLISHED")) {
         if(!window.confirm("Switch to a post? Article-only fields will be cleared and the article body converted to plain text."))return;
         setFields(previous=>({...publicationEditorFields({content_type:"POST",category:previous.category}),body_rich:plainTextToRichText(richTextToPlain(previous.body_rich))}));
      } else {
         setFields(previous=>({...publicationEditorFields({content_type:value,category:previous.category}),body_rich:previous.body_rich}));
      }
      setRights(false);
   }
   function chooseImage(event) {
      const file=event.target.files?.[0];
      if(!file)return;
      if(file.size<=0 || file.size>5*1024*1024 || (file.type && !["image/png","image/jpeg","image/webp"].includes(file.type))){
         setError("Choose a JPEG, PNG or WebP image no larger than 5 MiB.");
         event.target.value="";return;
      }
      setImageFile(file);setImageRemove(false);setImageAlt("");setImageCredit("");setImageRights(false);setError("");setStatus("");
   }
   function resetImage() {
      setImageFile(null);setImageRemove(false);setImageAlt(saved?.image_alt || "");setImageCredit(saved?.image_credit || "");setImageRights(false);
      if(fileRef.current)fileRef.current.value="";
   }
   function removeImage() {
      setImageFile(null);setImageRemove(!!saved?.has_image);setImageAlt("");setImageCredit("");setImageRights(false);setStatus("");
      if(fileRef.current)fileRef.current.value="";
   }
   function close() {
      if(busy || actionRef.current)return;
      if(dirty && !window.confirm("Discard your unsaved changes? Previously saved content will remain."))return;
      onClose();
   }
   async function reload() {
      if(!saved || busy || !window.confirm("Reload the latest saved version? Unsaved changes will be lost."))return;
      setBusy(true);actionRef.current=true;
      try {onReload(await authFetch(endpoint+`${saved.id}/`));}
      catch(err){setError(errorMessage(err));}
      finally {setBusy(false);actionRef.current=false;}
   }

   async function save(mode) {
      if(actionRef.current || !editable || conflict || (mode==="publish" && !canPublish))return;
      const imageIssue=publicationImageIssue(imageFile,imageAlt,imageCredit,imageRights);
      const payload=publicationContentPayload(fields);
      if(imageIssue){setError(imageIssue);return;}
      if(mode==="publish" || published){
         if(!richTextToPlain(fields.body_rich).trim()){setError("Enter content before publishing.");return;}
         if(article && !payload.title){setError("Enter an article title.");return;}
         if(republished && (!payload.original_source_url || !payload.republication_mode)){setError("Enter the original source URL and republication format.");return;}
         if(republished && (mode==="publish" || contentChanged) && !rights){setError("Confirm permission to republish the article.");return;}
      }
      if(mode==="publish" && !window.confirm(`Publish this ${kind.toLowerCase()} as ${organization.name}? It will be visible to Community readers.`))return;
      actionRef.current=true;setBusy(true);setError("");setStatus("");
      let current=saved, textSaved=false;
      try {
         if(!current) {
            current=await authFetch(endpoint,{method:"POST",body:{...payload,content_type:fields.content_type}});
            setSaved(current);setBaseline(publicationContentPayload(publicationEditorFields(current)));setFields(publicationEditorFields(current));textSaved=true;
         } else if(contentChanged) {
            current=await authFetch(endpoint+`${current.id}/`,{method:"PATCH",body:{...payload,expected_revision:current.revision,rights_confirmed:rights}});
            setSaved(current);setBaseline(publicationContentPayload(publicationEditorFields(current)));setFields(publicationEditorFields(current));textSaved=true;
         }
         if(imageFile || imageRemove) {
            let result;
            if(imageFile) {
               const form=new FormData();form.append("image",imageFile);form.append("expected_revision",String(current.revision));
               form.append("alt",imageAlt.trim());form.append("credit",imageCredit.trim());form.append("rights_confirmed","true");
               result=await authFetch(endpoint+`${current.id}/image/`,{method:"PUT",body:form});
            } else {
               result=await authFetch(endpoint+`${current.id}/image/`,{method:"DELETE",body:{expected_revision:current.revision}});
            }
            current={...current,...result};
            setSaved(current);setImageFile(null);setImageRemove(false);setImageRights(false);
            setImageAlt(current.image_alt || "");setImageCredit(current.image_credit || "");
            if(fileRef.current)fileRef.current.value="";
            textSaved=true;
         }
         if(mode==="publish") {
            await authFetch(endpoint+`${current.id}/publish/`,{method:"POST",body:{expected_revision:current.revision,rights_confirmed:rights}});
            addToast({type:"success",message:`${kind} published.`});onSaved("published");return;
         }
         addToast({type:"success",message:published?"Changes saved.":"Draft saved."});
         setStatus(published?"Changes saved.":"Draft saved privately.");
         onSaved(published?"published":"drafts");
      } catch(err) {
         setConflict(err?.status===409);
         setError(errorMessage(err));
         if(textSaved) setStatus(mode==="publish" && !published ? "Your saved content remains a draft. Publishing did not finish." : "Some changes were saved. The remaining action did not finish.");
      } finally {actionRef.current=false;setBusy(false);}
   }
   return <section className="partner-publication-page partner-composer" aria-labelledby="partner-composer-heading">
      <Button variant="ghost" onClick={close} disabled={busy}>← Organization posts</Button>
      <header><h1 id="partner-composer-heading">{!saved?"Create post":editable?published?`Edit ${kind.toLowerCase()}`:`Edit ${kind.toLowerCase()} draft`:`${kind} details`}</h1>
         <p>Publishing as <strong>{organization?.name}</strong></p>
         {saved && <p className="partner-post-meta">{saved.state==="DRAFT"?"Private draft":saved.state==="REMOVED"?"Removed by Platform Safety":saved.state==="WITHDRAWN"?"Withdrawn":"Published"}</p>}
      </header>
      {!publicAvailable && !published && <p className="partner-source-note">You can save a draft now. Enable the organization's public profile before publishing.</p>}
      {!editable && <p role="note">This content is read-only for your account or its current status.</p>}
      {error && <div ref={errorRef} tabIndex={-1} role="alert" className="partner-composer-error"><p>{error}</p>{conflict && saved && <Button variant="secondary" onClick={reload} disabled={busy}>Reload latest</Button>}</div>}
      {status && <p role="status">{status}</p>}
      <fieldset disabled={!editable || busy || conflict} className="partner-composer-fields">
         {!saved && <div className="partner-publishing-filters" aria-label="Publication format">
            {["POST","ARTICLE"].map(value=><button key={value} type="button" aria-pressed={fields.content_type===value} onClick={()=>chooseType(value)}>{value==="POST"?"Post":"Article"}</button>)}
         </div>}
         {article && <label>Article title<input value={fields.title} maxLength={255} onChange={e=>update("title",e.target.value)} placeholder="Enter article title"/></label>}
         <label>Category (optional)<select value={fields.category} onChange={e=>update("category",e.target.value)}>{CATEGORIES.map(([value,label])=><option key={label} value={value}>{label}</option>)}</select></label>
         <div><p className="partner-field-label">{article?"Article content":"Post content"}</p>
            {editable?<RichTextEditor key={fields.content_type} profile={article?"publication":"discussion"} value={fields.body_rich} onChange={v=>update("body_rich",v)} ariaLabel={article?"Article content":"Post content"} placeholder={article?"Write your article…":"What would your organization like to share?"} disabled={busy || conflict}/>:<RichTextRenderer profile={article?"publication":"discussion"} value={fields.body_rich} fallbackText={saved?.body || ""}/>}
         </div>
         {article && <>
            <label>Byline (optional)<input value={fields.byline} maxLength={255} onChange={e=>update("byline",e.target.value)} placeholder="Author name"/></label>
            <label>Article origin<select value={fields.article_origin} onChange={e=>{update("article_origin",e.target.value);setRights(false);}}><option value="ORIGINAL">Original article</option><option value="REPUBLISHED">Previously published article</option></select></label>
            {republished && <div className="partner-composer-subsection">
               <label>Republication format<select value={fields.republication_mode} onChange={e=>update("republication_mode",e.target.value)}><option value="">Choose format</option><option value="FULL">Full article</option><option value="EXCERPT">Excerpt or summary</option></select></label>
               <label>Original article URL<input type="url" value={fields.original_source_url} maxLength={2000} onChange={e=>update("original_source_url",e.target.value)} placeholder="https://…"/></label>
               <label>Original publication date (optional)<input type="date" value={fields.original_published_at} onChange={e=>update("original_published_at",e.target.value)}/></label>
               {editable && <label className="partner-check"><input type="checkbox" checked={rights} onChange={e=>setRights(e.target.checked)}/> I confirm that our organization has permission to republish this content.</label>}
            </div>}
         </>}
         <div className="partner-composer-subsection">
            <p className="partner-field-label">{article?"Cover image":"Image"} (optional)</p>
            <ImagePreview source={source} privateImage={!published} file={imageFile} alt={imageAlt}/>
            {imageHidden && saved?.has_image && !imageFile && <p className="partner-post-meta">Image is not publicly available.</p>}
            {saved?.has_image && imageRemove && <p>Image will be removed when you save.</p>}
            {editable && <>
               <label>{saved?.has_image && !imageRemove ? "Replace image" : "Choose image"}<input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" onChange={chooseImage}/></label>
               <p className="partner-post-meta">One JPEG, PNG or WebP image, up to 5 MiB.</p>
               {(imageFile || (saved?.has_image && !imageRemove)) && <div className="partner-post-actions"><Button variant="secondary" onClick={removeImage}>Remove image</Button>{imageFile && saved?.has_image && <Button variant="ghost" onClick={resetImage}>Keep existing image</Button>}</div>}
               {imageRemove && <Button variant="ghost" onClick={resetImage}>Undo removal</Button>}
               {imageFile && <>
                  <label>Image description<input value={imageAlt} maxLength={500} onChange={e=>setImageAlt(e.target.value)} placeholder="Describe the image for readers"/></label>
                  <label>Image credit (optional)<input value={imageCredit} maxLength={255} onChange={e=>setImageCredit(e.target.value)}/></label>
                  <label className="partner-check"><input type="checkbox" checked={imageRights} onChange={e=>setImageRights(e.target.checked)}/> I confirm that our organization has permission to use this image.</label>
               </>}
            </>}
            {!imageFile && saved?.has_image && !imageRemove && <p className="partner-post-meta">{saved.image_alt}{saved.image_credit ? ` · ${saved.image_credit}`:""}</p>}
         </div>
      </fieldset>
      {editable && <div className="partner-composer-footer">
         <span className="partner-post-meta">{busy?"Saving…":dirty?"Unsaved changes":saved?"Saved":"Not saved yet"}</span>
         <Button variant="secondary" disabled={busy || conflict} onClick={()=>save("save")}>{published?"Save changes":"Save draft"}</Button>
         {!published && <Button disabled={busy || conflict || !canPublish} onClick={()=>save("publish")}>Publish {kind.toLowerCase()}</Button>}
      </div>}
   </section>;
}
