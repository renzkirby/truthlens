import SafetyReviewPanel from "../components/workspace/SafetyReviewPanel.jsx";
import { ManagementPageHeader } from "../components/management/ManagementUi";

import "./ManagementSafetyReviewPage.css";

function ManagementSafetyReviewPage() {
   return (
      <div className="management-page management-safety-page">
         <ManagementPageHeader
            title="Safety Review"
            subtitle="Review Community reports and manage warnings and restrictions."
         />
         <SafetyReviewPanel />
      </div>
   );
}

export default ManagementSafetyReviewPage;
