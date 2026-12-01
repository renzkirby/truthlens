import { useEffect, useRef, useState } from "react";
import { ImagePlus } from "lucide-react";
import PublicationConfirmDialog from "./PublicationConfirmDialog";
import { useAuth } from "../../hooks/useAuth";
import { useNotification } from "../../hooks/useNotification";
import { userFacingErrorMessage, userFacingFieldError } from "../../utils/userFacingError";
import { buildApiUrl } from "../../utils/api";
import { publicationEditorFields, publicationContentPayload, publicationImageIssue, publicationLabel, republicationFieldErrors } from "../../utils/partnerPublishing";
import { richTextToPlain, plainTextToRichText } from "../richtext/documentUtils";
import RichTextEditor from "../richtext/RichTextEditor";
import RichTextRenderer from "../richtext/RichTextRenderer";
import Button from "../ui/Button";

const CATEGORIES = [["","No category"],["GENERAL","General"],["MEDIA_LITERACY","Media literacy"],["ANNOUNCEMENT","Announcement"],["ADVISORY","Advisory"],["WARNING","Warning"],["EVENT","Event"]];

function LocalImagePreview({ file, alt }) {
   const [preview,setPreview] = useState(null);
   const [error,setError] = useState("");
   useEffect(() => {
      const objectUrl = URL.createObjectURL(file);
      let live = true;
      queueMicrotask(() => { if (live) setPreview(objectUrl); });
      return () => { live = false; URL.revokeObjectURL(objectUrl); };
   },[file]);
   return <>{preview && <img className="partner-post-image" src={preview} alt={alt || "Selected publication image"} onError={()=>setError("Image preview unavailable.")}/>}
      {error && <p role="status">{error}</p>}</>;
}

function PrivateImagePreview({ source, alt }) {
   const { authFetch } = useAuth();
   const [preview,setPreview] = useState(null);
   const [error,setError] = useState("");
   useEffect(() => {
      let live = true, objectUrl;
      authFetch(source,{responseType:"blob"}).then(blob=>{
         if (!live) return;
         if (!(blob instanceof Blob) || blob.type !== "image/png") throw new Error("Invalid image");
         objectUrl = URL.createObjectURL(blob); setPreview(objectUrl);
      }).catch(()=>{if(live)setError("Image preview unavailable.");});
      return ()=>{live=false;if(objectUrl)URL.revokeObjectURL(objectUrl);};
   },[authFetch,source]);
   return <>{preview && <img className="partner-post-image" src={preview} alt={alt || "Selected publication image"} onError={()=>setError("Image preview unavailable.")}/>}
      {error && <p role="status">{error}</p>}</>;
}

function PublicImagePreview({ source, alt }) {
   const [error,setError] = useState("");
   if (error) return <p role="status">{error}</p>;
   return <img className="partner-post-image" src={source} alt={alt || "Selected publication image"} onError={()=>setError("Image preview unavailable.")}/>;
}

function ImagePreview({ source, privateImage, file, alt }) {
   if (file) return <LocalImagePreview key={`${file.name}:${file.size}:${file.lastModified}`} file={file} alt={alt}/>;
   if (source && privateImage) return <PrivateImagePreview key={source} source={source} alt={alt}/>;
   if (source) return <PublicImagePreview key={source} source={source} alt={alt}/>;
   return null;
}

function errorMessage(error) {
   for (const field of ["body_rich","title","original_source_url","original_published_at","republication_mode","rights_confirmed","image","image_alt","image_credit","image_rights_confirmed"]) {
      const message = userFacingFieldError(error,field);
      if (message) return field === "title" && message === "Enter an article title." ? "Enter an article headline." : message;
   }
   return userFacingErrorMessage(error,{fallback:"We couldn't complete your changes. Try again.",conflictMessage:"This publication changed while you were working. Reload the latest version before continuing."});
}

export default function PartnerPublicationComposer({organization,initialPost,endpoint,canCreate,publicAvailable,onClose,onSaved,onPersisted,onReload}) {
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
   const [fieldErrors,setFieldErrors] = useState({});
   const [confirmation,setConfirmation] = useState(null);
   const [dragging,setDragging] = useState(false);
   const bypassNavigation = useRef(false);
   const dragDepth = useRef(0);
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
         if (bypassNavigation.current) return;
         event.preventDefault(); event.stopPropagation();
         if (busy) return;
         setConfirmation({title:"Leave this page?",message:"Unsaved changes will be lost. Previously saved content will remain.",label:"Leave page",destructive:true,action:()=>{
            setConfirmation(null); bypassNavigation.current=true;
            try { anchor.click(); } finally { bypassNavigation.current=false; }
         }});
      };
      window.addEventListener("beforeunload",warn);
      document.addEventListener("click",guard,true);
      return ()=>{window.removeEventListener("beforeunload",warn);document.removeEventListener("click",guard,true);};
   },[dirty,busy]);
   useEffect(()=>{if(error)errorRef.current?.focus();},[error]);

   function update(name,value) {
      setFields(previous=>({...previous,[name]:value}));
      setFieldErrors(previous=>name==="article_origin"?{}:({...previous,[name]:undefined}));
      setStatus("");
   }
   function chooseType(value) {
      if(saved || value===fields.content_type) return;
      if(value==="POST" && fields.content_type==="ARTICLE" && (fields.body_rich || fields.title || fields.byline || fields.article_origin==="REPUBLISHED")) {
         setConfirmation({title:"Switch to a post?",message:"Article-only fields will be cleared and the article body converted to plain text.",label:"Switch to post",action:()=>{
            setConfirmation(null); setFields(previous=>({...publicationEditorFields({content_type:"POST",category:previous.category}),body_rich:plainTextToRichText(richTextToPlain(previous.body_rich))})); setRights(false); setFieldErrors({});
         }}); return;
      } else {
         setFields(previous=>({...publicationEditorFields({content_type:value,category:previous.category}),body_rich:previous.body_rich}));
      }
      setRights(false);setFieldErrors({});
   }
   function chooseImage(file) {
      if(!file || !editable || busy || conflict)return;
      if(file.size<=0 || file.size>5*1024*1024 || (file.type && !["image/png","image/jpeg","image/webp"].includes(file.type))){
         setError("Choose a JPEG, PNG or WebP image no larger than 5 MiB.");
         if(fileRef.current)fileRef.current.value="";return;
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
      if(dirty){setConfirmation({title:"Discard unsaved changes?",message:"Previously saved content will remain.",label:"Discard changes",destructive:true,action:()=>{setConfirmation(null);onClose();}});return;}
      onClose();
   }
   async function reload(confirmed = false) {
      if(!saved || busy || actionRef.current)return;
      if(!confirmed){setConfirmation({title:"Reload saved version?",message:"Unsaved changes will be lost.",label:"Reload version",action:()=>{setConfirmation(null);reload(true);}});return;}
      setBusy(true);actionRef.current=true;
      try {onReload(await authFetch(endpoint+`${saved.id}/`));}
      catch(err){setError(errorMessage(err));}
      finally {setBusy(false);actionRef.current=false;}
   }

   async function save(mode, confirmed = false) {
      if(actionRef.current || !editable || conflict || (mode==="publish" && !canPublish))return;
      setError("");setFieldErrors({});
      const imageIssue=publicationImageIssue(imageFile,imageAlt,imageCredit,imageRights);
      const payload=publicationContentPayload(fields);
      if(imageIssue){setError(imageIssue);return;}
      if(mode==="publish" || published){
         if(!richTextToPlain(fields.body_rich).trim()){setError("Enter content before publishing.");return;}
         if(article && !payload.title){setFieldErrors({title:"Enter an article headline."});requestAnimationFrame(()=>document.getElementById("partner-field-title")?.focus());return;}
         if(republished){
            const issues=republicationFieldErrors(payload);
            setFieldErrors(issues);
            if(Object.keys(issues).length){
               const first=Object.keys(issues)[0];
               requestAnimationFrame(()=>document.getElementById(`partner-field-${first}`)?.focus());
               return;
            }
         }
         if(republished && (mode==="publish" || contentChanged) && !rights){setError("Confirm permission to republish the article.");return;}
      }
      if(mode==="publish" && !confirmed){setConfirmation({title:`Publish ${kind.toLowerCase()}?`,message:`Your ${kind.toLowerCase()} will be published as ${organization.name} and visible to Community readers.`,label:`Publish ${kind.toLowerCase()}`,action:()=>{setConfirmation(null);save(mode,true);}});return;}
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
         setStatus(published?"Changes saved.":"Draft saved privately. You can keep editing.");
         onPersisted?.(published?"published":"drafts");
      } catch(err) {
         setConflict(err?.status===409);
         setError(errorMessage(err));
         if(textSaved) setStatus(mode==="publish" && !published ? "Your saved content remains a draft. Publishing did not finish." : "Some changes were saved. The remaining action did not finish.");
      } finally {actionRef.current=false;setBusy(false);}
   }
   return <section className="partner-publication-page partner-composer" aria-labelledby="partner-composer-heading">
      <Button variant="ghost" onClick={close} disabled={busy}>← Organization publications</Button>
      <header><h1 id="partner-composer-heading">{!saved?`Create ${kind.toLowerCase()}`:editable?published?`Edit ${kind.toLowerCase()}`:`Edit ${kind.toLowerCase()} draft`:`${kind} details`}</h1>
         <p>Publishing as <strong>{organization?.name}</strong></p>
         {saved && <p className="partner-post-meta">{saved.state==="DRAFT"?"Private draft":saved.state==="REMOVED"?"Removed by Platform Safety":saved.state==="WITHDRAWN"?"Withdrawn":"Published"}</p>}
      </header>
      {!publicAvailable && !published && <p className="partner-source-note">You can save a draft now. Enable the organization's public profile before publishing.</p>}
      {!editable && <p role="note">This content is read-only for your account or its current status.</p>}
      {error && <div ref={errorRef} tabIndex={-1} role="alert" className="partner-composer-error"><p>{error}</p>{conflict && saved && <Button variant="secondary" onClick={()=>reload()} disabled={busy}>Reload latest</Button>}</div>}
      {status && <p role="status">{status}</p>}
      <fieldset disabled={!editable || busy || conflict} className="partner-composer-fields">
         {!saved && <div className="partner-publishing-filters" aria-label="Publication format">
            {["POST","ARTICLE"].map(value=><button key={value} type="button" aria-pressed={fields.content_type===value} onClick={()=>chooseType(value)}>{value==="POST"?"Post":"Article"}</button>)}
         </div>}
         {article && <label><span>Headline <span className="partner-required" aria-hidden="true">*</span></span><input autoComplete="off" id="partner-field-title" required aria-invalid={!!fieldErrors.title} aria-describedby={fieldErrors.title?"partner-headline-error":undefined} value={fields.title} maxLength={255} onChange={e=>update("title",e.target.value)} placeholder="Enter your article headline"/>{fieldErrors.title && <small id="partner-headline-error" className="partner-field-error" role="alert">{fieldErrors.title}</small>}</label>}
         <label>Category (optional)<select value={fields.category} onChange={e=>update("category",e.target.value)}>{CATEGORIES.map(([value,label])=><option key={label} value={value}>{label}</option>)}</select></label>
         <div><p className="partner-field-label">{article?"Article content":"Post content"} <span className="partner-required" aria-hidden="true">*</span></p>
            {editable?<RichTextEditor key={fields.content_type} profile={article?"publication":"discussion"} value={fields.body_rich} onChange={v=>update("body_rich",v)} ariaLabel={article?"Article content":"Post content"} placeholder={article?"Write your article…":"What would your organization like to share?"} disabled={busy || conflict}/>:<RichTextRenderer profile={article?"publication":"discussion"} value={fields.body_rich} fallbackText={saved?.body || ""}/>}
         </div>
         {article && <>
            <label>Byline (optional)<input autoComplete="off" value={fields.byline} maxLength={255} onChange={e=>update("byline",e.target.value)} placeholder="Author name"/></label>
            <label>Article origin<select value={fields.article_origin} onChange={e=>{update("article_origin",e.target.value);setRights(false);}}><option value="ORIGINAL">Original article</option><option value="REPUBLISHED">Previously published article</option></select></label>
            {republished && <div className="partner-composer-subsection">
               <label><span>Republication format <span className="partner-required" aria-hidden="true">*</span></span><select id="partner-field-republication_mode" required aria-invalid={!!fieldErrors.republication_mode} aria-describedby={fieldErrors.republication_mode?"partner-format-error":undefined} value={fields.republication_mode} onChange={e=>update("republication_mode",e.target.value)}><option value="">Choose format</option><option value="FULL">Full article</option><option value="EXCERPT">Excerpt or summary</option></select>{fieldErrors.republication_mode && <small id="partner-format-error" className="partner-field-error" role="alert">{fieldErrors.republication_mode}</small>}</label>
               <label><span>Original article URL <span className="partner-required" aria-hidden="true">*</span></span><input autoComplete="off" id="partner-field-original_source_url" type="url" required aria-invalid={!!fieldErrors.original_source_url} aria-describedby={fieldErrors.original_source_url?"partner-url-error":undefined} value={fields.original_source_url} maxLength={2000} onChange={e=>update("original_source_url",e.target.value)} placeholder="https://…"/>{fieldErrors.original_source_url && <small id="partner-url-error" className="partner-field-error" role="alert">{fieldErrors.original_source_url}</small>}</label>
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
               <div className={`partner-image-dropzone ${dragging?"is-dragging":""}`}
                  onDragEnter={e=>{e.preventDefault();if(!busy&&!conflict){dragDepth.current++;setDragging(true);}}}
                  onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect=busy||conflict?"none":"copy";}}
                  onDragLeave={e=>{e.preventDefault();dragDepth.current=Math.max(0,dragDepth.current-1);if(!dragDepth.current)setDragging(false);}}
                  onDrop={e=>{e.preventDefault();dragDepth.current=0;setDragging(false);if(busy||conflict)return;if(e.dataTransfer.files.length!==1){setError("Choose one image at a time.");return;}chooseImage(e.dataTransfer.files[0]);}}>
                  <ImagePlus size={28} aria-hidden="true"/>
                  <strong>{imageFile?imageFile.name:"Drag and drop an image here"}</strong>
                  <span className="partner-post-meta">{imageFile?"Drop another image to replace it":"JPEG, PNG or WebP · Up to 5 MB"}</span>
                  <input ref={fileRef} type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={e=>{chooseImage(e.target.files?.[0]);e.target.value="";}}/>
                  <Button variant="secondary" onClick={()=>fileRef.current?.click()}>{imageFile || (saved?.has_image&&!imageRemove)?"Replace image":"Browse files"}</Button>
               </div>
               {(imageFile || (saved?.has_image && !imageRemove)) && <div className="partner-post-actions"><Button variant="secondary" onClick={removeImage}>Remove image</Button>{imageFile && saved?.has_image && <Button variant="ghost" onClick={resetImage}>Keep existing image</Button>}</div>}
               {imageRemove && <Button variant="ghost" onClick={resetImage}>Undo removal</Button>}
               {imageFile && <>
                  <details className="partner-image-details"><summary>Image details (optional)</summary>
                  <label>Image description (optional)<input autoComplete="off" value={imageAlt} maxLength={500} onChange={e=>setImageAlt(e.target.value)} placeholder="Describe the image for screen readers"/></label>
                  <label>Image credit (optional)<input autoComplete="off" value={imageCredit} maxLength={255} onChange={e=>setImageCredit(e.target.value)}/></label></details>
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
      {confirmation && <PublicationConfirmDialog confirmation={confirmation} onClose={()=>setConfirmation(null)} busy={busy}/>}
   </section>;
}
