from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

# Import all models
from .user import User, Role, UserRole, Permission, RolePermission, RoleAccess, AccessTrial
from .product import Material, Product, ProductSpecification, ProductPackaging, ProductCategory
from .product_excel_schema import ProductNew, ProductVersion
from .warehouse import WarehouseZone, WarehouseLocation, Inventory, InventoryMovement
from .sales import Customer, SalesOrder, SalesOrderCustomerPO, SalesOrderItem, ForecastHeader, ForecastLine, ForecastLineConversion, ForecastLineMonth
from .purchasing import Supplier, PurchaseOrder, PurchaseOrderItem, PurchaseOrderItemSchedule, GoodsReceivedNote, GRNItem, PurchaseReturn, PurchaseReturnItem, PurchaseRequisition, PRItem
from .ews import EWSPrediction
from .production import (
    Machine, WorkOrder, ProductionRecord, BillOfMaterials, BOMItem, 
    ProductionSchedule, ShiftProduction, DowntimeRecord, WeeklyProductionPlan, 
    WeeklyProductionPlanItem, ProductChangeover, PackingList, PackingListItem,
    WIPStock, WIPStockMovement,
    LiveMonitoringCheck, LiveMonitoringChecklistAnswer
)
from .quality import QualityTest, QualityInspection, CAPA, QualityStandard
from .shipping import ShippingOrder, ShippingItem, DeliveryTracking, LogisticsProvider, HandlingUnit, DeliveryNotePrint
from .surat_jalan import SuratJalanUji, SuratJalanUjiBaris
from .mbf_report import MBFReport, MBFReportDetail
from .returns import CustomerReturn, ReturnItem, ReturnQCRecord, ReturnDisposition
from .finance import Invoice, InvoiceItem, Payment, AccountingEntry, CostCenter, Account, PaymentAllocation, PaymentLine, CreditMemo, CreditMemoApplication
from .hr import Employee, Department, ShiftSchedule, Attendance, Leave, EmployeeRoster, OutsourcingVendor, PieceworkLog, AttendanceCorrectionRequest, AttendanceReconciliationFlag, WorkSchedule
from .hr_extended import (
    PayrollPeriod, PayrollRecord, SalaryComponent, EmployeeSalaryComponent,
    AppraisalCycle, AppraisalTemplate, AppraisalCriteria, EmployeeAppraisal, AppraisalScore,
    TrainingCategory, TrainingProgram, TrainingSession, TrainingEnrollment, TrainingRequest,
    WorkRoster, WorkRosterAssignment, EmployeeSkill, RosterTemplate
)
from .maintenance import MaintenanceSchedule, MaintenanceRecord, MaintenanceTask, EquipmentHistory
from .asset_management import Asset, DepreciationSchedule, AssetTransfer, AssetValuation, SparePart, SparePartMovement
from .fingerprint import FingerprintUser, FingerprintLog, AttendanceSchedule, AttendanceAdjustment
from .record_attachment import RecordAttachment
from .purchase_down_payment import PurchaseDownPayment, PurchaseDownPaymentAllocation
from .spare_part_ext import MachineSparePart, SparePartRequest, SparePartRequestItem, MaintenanceSchedulePart
from .rnd import (
    RNDProject, RNDFormula, RNDFormulaItem, RNDExperiment, 
    RNDApprovalLog, RNDConversionRecord,
    RNDProjectStage, RNDApprovalStatus, RNDExperimentStatus
)
from .waste import WasteRecord, WasteCategory, WasteTarget, WasteDisposal
from .oee import OEERecord, OEEDowntimeRecord, QualityDefect, MachinePerformance
from .quality_enhanced import (
    QualityMetrics, QualityAlert, QualityTarget, QualityAnalytics,
    QualityAudit, QualityTraining, QualityCompetency
)
from .warehouse_enhanced import (
    WarehouseAnalytics, ProductABCClassification,
    WarehouseAlert, WarehouseOptimization, StockMovementForecast
)
from .stock_opname import StockOpnameOrder, StockOpnameItem
from .notification import Notification, SystemAlert, NotificationPreference
from .backup import BackupRecord
from .integration import IntegrationLog, ThirdPartyAPI
from .report_scheduler import ScheduledReport
from .custom_report import CustomReportDefinition
from .analytics import AnalyticsReport, KPI, MetricData
from .settings import SystemSetting, CompanyProfile
from .settings_extended import (
    AdvancedUserRole, AdvancedPermission, AdvancedRolePermission,
    AdvancedUserRoleAssignment, AuditLog, SystemConfiguration, BackupConfiguration
)
from .workflow_integration import (
    WorkflowStep, MRPRequirement, ProductionBuffer, WorkflowAutomation
)
from .product_new_schema import InventoryItemNew, BOMItemNew, WorkOrderNew
from .bom_history import BOMHistory, BOMImportLog
from .custom_bom import CustomBOM, CustomBOMItem
from .kpi_target import KPITarget, seed_kpi_targets
from .user_manual import ManualCategory, ManualArticle, ManualFAQ
from .work_order_bom import WorkOrderBOMItem
from .converting import ConvertingMachine, ConvertingProduction
from .uom import UnitOfMeasure, UoMConversion
from .pre_shift_checklist import (
    PreShiftChecklistItem, PreShiftChecklistMachineItem,
    PreShiftChecklistSubmission, PreShiftChecklistAnswer,
    PreShiftChecklistAuditLog, PreShiftChecklistCorrectiveAction
)
from .dcc import (
    DccDocument, DccDocumentRevision, DccDocumentDistribution,
    DccDocumentReview, DccChangeNotice, DccQualityRecord,
    CapaRequest, CapaInvestigation, CapaVerification,
    CapaMonthlyReport, InternalMemo, InternalMemoDistribution,
    DccDestructionLog
)
from .wms_advanced import (
    MaterialConsumption, InventoryTransaction, PickList, PickListItem,
    StockTransferOrder, StockTransferItem, CycleCountSchedule
)
from .expense import Expense, Reimbursement, ReimbursementApproval
from .bank_transfer import BankTransfer
from .production_roll import ProductionRoll
from .petty_cash import PettyCashFund, PettyCashTransaction, PettyCashReplenishment, PettyCashCategoryAccount
from .material_usage import MaterialUsage, MaterialUsageItem
from .rencana_bulanan import MonthlyPlanItem, MonthlyPlanSource
from .efisiensi_mesin import MachineEfficiency
from .spk_batch import BatchClosing, BatchClosingItem, FGTransferOrder, MixingTank, ProductProductionSetting
from .laporan_harian import DailyProductionReport
from .purchase_voucher import PurchaseVoucher, PurchaseVoucherAttachment, PurchaseVoucherItem
from .spc import SPCParameter, SPCProductSpec, SPCSample, SPCMeasurement, SPCControlLimitHistory
from .accurate import AccurateConfig, AccurateItemMapping, AccurateSyncLog
from .spk import SPKWarehouseStageLog
from .machine_layout import MachineLayoutWing, MachineLayoutNode, MachineAlias
from .warehouse_adjustment import InventoryAdjustment, InventoryTransfer
from .stock_transfer import StockTransfer, StockTransferLine, StockTransferReceipt, StockTransferReceiptLine
from .batch_scheduling import (
    ProductionRecipe, GlobalCalendar, ExceptionCalendar,
    MachineCalendarOverride, ProductionBatch
)
from .document_management import (
    DocumentTemplate, TemplateVersion, Document, DocumentRevision,
    DocumentCategory, DocumentAttachment, DocumentLog
)
# Import to ensure models are registered
from . import product_new_schema

__all__ = [
    'db',
    # User models
    'User', 'Role', 'UserRole', 'Permission', 'RolePermission', 'RoleAccess', 'AccessTrial',
    # Product models
    'Material', 'Product', 'ProductSpecification', 'ProductPackaging', 'ProductCategory',
    # Warehouse models
    'WarehouseZone', 'WarehouseLocation', 'Inventory', 'InventoryMovement',
    # Sales models
    'Customer', 'SalesOrder', 'SalesOrderCustomerPO', 'SalesOrderItem', 'ForecastHeader', 'ForecastLine', 'ForecastLineConversion', 'ForecastLineMonth',
    # Purchasing models
    'Supplier', 'PurchaseOrder', 'PurchaseOrderItem', 'PurchaseOrderItemSchedule', 'GoodsReceivedNote', 'GRNItem',
    # Production models
    'Machine', 'WorkOrder', 'ProductionRecord', 'BillOfMaterials', 'BOMItem', 'ProductionSchedule', 'ShiftProduction', 'DowntimeRecord', 'WeeklyProductionPlan', 'WeeklyProductionPlanItem', 'ProductChangeover',
    'PackingList', 'PackingListItem', 'WIPStock', 'WIPStockMovement', 'LiveMonitoringCheck',
    # Quality models
    'QualityTest', 'QualityInspection', 'CAPA', 'QualityStandard',
    # Shipping models
    'ShippingOrder', 'ShippingItem', 'DeliveryTracking', 'LogisticsProvider', 'HandlingUnit', 'DeliveryNotePrint',
    'SuratJalanUji', 'SuratJalanUjiBaris',
    # Returns models
    'CustomerReturn', 'ReturnItem', 'ReturnQCRecord', 'ReturnDisposition',
    # Finance models
    'Invoice', 'InvoiceItem', 'Payment', 'AccountingEntry', 'CostCenter', 'Account', 'PaymentAllocation', 'PaymentLine', 'CreditMemo', 'CreditMemoApplication',
    # HR models
    'Employee', 'Department', 'ShiftSchedule', 'Attendance', 'Leave', 'EmployeeRoster',
    'OutsourcingVendor', 'PieceworkLog', 'AttendanceCorrectionRequest', 'AttendanceReconciliationFlag', 'WorkSchedule',
    # HR Extended models
    'PayrollPeriod', 'PayrollRecord', 'SalaryComponent', 'EmployeeSalaryComponent',
    'AppraisalCycle', 'AppraisalTemplate', 'AppraisalCriteria', 'EmployeeAppraisal', 'AppraisalScore',
    'TrainingCategory', 'TrainingProgram', 'TrainingSession', 'TrainingEnrollment', 'TrainingRequest',
    'WorkRoster', 'WorkRosterAssignment', 'EmployeeSkill', 'RosterTemplate',
    # Maintenance models
    'MaintenanceSchedule', 'MaintenanceRecord', 'MaintenanceTask', 'EquipmentHistory',
    # Asset Management models
    'Asset', 'DepreciationSchedule', 'AssetTransfer', 'AssetValuation', 'SparePart', 'SparePartMovement', 'FingerprintUser', 'FingerprintLog', 'AttendanceSchedule', 'AttendanceAdjustment', 'PurchaseDownPayment', 'RecordAttachment', 'NotificationPreference', 'PurchaseDownPaymentAllocation', 'MachineSparePart', 'SparePartRequest', 'SparePartRequestItem', 'MaintenanceSchedulePart',
    # R&D models (legacy)
    # RND models (new)
    'RNDProject', 'RNDFormula', 'RNDFormulaItem', 'RNDExperiment', 'RNDApprovalLog', 'RNDConversionRecord',
    'RNDProjectStage', 'RNDApprovalStatus', 'RNDExperimentStatus',
    # Waste models
    'WasteRecord', 'WasteCategory', 'WasteTarget', 'WasteDisposal',
    # OEE models
    'OEERecord', 'OEEDowntimeRecord', 'QualityDefect', 'MachinePerformance',
    # Quality Enhanced models
    'QualityMetrics', 'QualityAlert', 'QualityTarget', 'QualityAnalytics',
    'QualityAudit', 'QualityTraining', 'QualityCompetency',
    # Notification models
    'Notification', 'SystemAlert',
    # Backup models
    'BackupRecord',
    # Integration models
    'IntegrationLog', 'ThirdPartyAPI',
    'ScheduledReport',
    'CustomReportDefinition',
    # Analytics models
    'AnalyticsReport', 'KPI', 'MetricData',
    # Settings models
    'SystemSetting', 'CompanyProfile',
    # Extended Settings models
    'AdvancedUserRole', 'AdvancedPermission', 'AdvancedRolePermission',
    'AdvancedUserRoleAssignment', 'AuditLog', 'SystemConfiguration', 'BackupConfiguration',
    # Extended Integration models
    # Workflow Integration models
    'WorkflowStep', 'MRPRequirement', 'ProductionBuffer', 'WorkflowAutomation',
    # New Product Schema models
    'ProductNew', 'ProductVersion', 'InventoryItemNew', 'BOMItemNew', 'WorkOrderNew',
    # BOM History models
    'BOMHistory', 'BOMImportLog',
    # KPI Target models
    'KPITarget', 'seed_kpi_targets',
    # User Manual models
    'ManualCategory', 'ManualArticle', 'ManualFAQ',
    # Group Chat models
    # Converting models
    'ConvertingMachine', 'ConvertingProduction',
    # UoM models
    'UnitOfMeasure', 'UoMConversion',
    # Pre-Shift Checklist models
    'PreShiftChecklistItem', 'PreShiftChecklistMachineItem',
    'PreShiftChecklistSubmission', 'PreShiftChecklistAnswer',
    'PreShiftChecklistAuditLog', 'PreShiftChecklistCorrectiveAction',
    # DCC & CAPA models (13 tabel sesuai Implementation Plan)
    'DccDocument', 'DccDocumentRevision', 'DccDocumentDistribution',
    'DccDocumentReview', 'DccChangeNotice', 'DccQualityRecord',
    'CapaRequest', 'CapaInvestigation', 'CapaVerification',
    'CapaMonthlyReport', 'InternalMemo', 'InternalMemoDistribution',
    'DccDestructionLog',
    # WMS Advanced models
    'MaterialConsumption', 'InventoryTransaction', 'PickList', 'PickListItem',
    'StockTransferOrder', 'StockTransferItem', 'CycleCountSchedule',
    # Expense models
    'Expense', 'Reimbursement', 'ReimbursementApproval',
    'PettyCashFund', 'PettyCashTransaction', 'PettyCashReplenishment', 'PettyCashCategoryAccount',
    'PurchaseVoucher', 'PurchaseVoucherItem', 'PurchaseVoucherAttachment',
    'MaterialUsage', 'MaterialUsageItem',
    'MonthlyPlanItem', 'MonthlyPlanSource',
    'MachineEfficiency', 'BatchClosing', 'BatchClosingItem', 'FGTransferOrder', 'MixingTank', 'ProductProductionSetting',
    'DailyProductionReport',
    'BankTransfer', 'ProductionRoll',
    'StockTransfer', 'StockTransferLine', 'StockTransferReceipt', 'StockTransferReceiptLine',
    # Accurate models
    'AccurateConfig', 'AccurateItemMapping', 'AccurateSyncLog',
    # Machine Layout Visualization models
    'MachineLayoutWing', 'MachineLayoutNode', 'MachineAlias',
    # Warehouse Adjustment models
    'InventoryAdjustment', 'InventoryTransfer',
    # Batch Scheduling models
    'ProductionRecipe', 'GlobalCalendar', 'ExceptionCalendar',
    'MachineCalendarOverride', 'ProductionBatch',
    # Document Management / Print Template Designer models
    'DocumentTemplate', 'TemplateVersion', 'Document', 'DocumentRevision',
    'DocumentCategory', 'DocumentAttachment', 'DocumentLog',
]
