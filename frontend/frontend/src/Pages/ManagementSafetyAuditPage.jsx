import AccountabilityPanel from "../components/workspace/AccountabilityPanel.jsx";
import { ManagementPageHeader } from "../components/management/ManagementUi";

function ManagementSafetyAuditPage() {
   return (
      <div className="management-page">
         <ManagementPageHeader
            title="Safety History"
            subtitle="View past moderation decisions, warnings, restrictions, and review outcomes."
         />

         <AccountabilityPanel scope="platform" />
      </div>
   );
}

export default ManagementSafetyAuditPage;
