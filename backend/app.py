from flask import Flask, request, jsonify

from flask_cors import CORS
from flask_caching import Cache

from flask_migrate import Migrate

from middleware.i18n import setup_i18n_middleware

from flask_jwt_extended import JWTManager

from flask_bcrypt import Bcrypt

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from utils.rate_limiter import get_client_ip
from flask_talisman import Talisman
from flasgger import Swagger
import sentry_sdk
from sentry_sdk.integrations.flask import FlaskIntegration
from config import Config

from models import db

from routes import register_routes

from extensions import socketio

import os

import logging

class NoSuccessFilter(logging.Filter):
    def filter(self, record):
        msg = record.getMessage()
        return "200" not in msg and "304" not in msg and "OPTIONS" not in msg

logging.getLogger("werkzeug").setLevel(logging.ERROR)



def create_app(config_class=Config):

    """Application factory pattern"""

    app = Flask(__name__)

    app.config.from_object(config_class)

    


    # Initialize Sentry error monitoring
    sentry_dsn = os.getenv('SENTRY_DSN')
    if sentry_dsn:
        sentry_sdk.init(
            dsn=sentry_dsn,
            integrations=[FlaskIntegration()],
            traces_sample_rate=0.1,  # Sample 10% of transactions for performance monitoring
            environment=os.getenv('SENTRY_ENVIRONMENT', 'production'),
            send_default_pii=False  # Don't send personally identifiable information
        )
    
    # Setup logging

    from utils.logger import setup_logging, log_request, log_exception

    app_logger, access_logger = setup_logging(app)

    

    # Log request middleware

    before_req, after_req = log_request(access_logger)

    app.before_request(before_req)

    app.after_request(after_req)

    

    # Log unhandled exceptions

    app.register_error_handler(Exception, log_exception(app_logger))

    # Harga & nilai barang hanya untuk pemegang izin harga.lihat - dibuang dari
    # SETIAP jawaban JSON, bukan ditambal per route (Presdir 2026-12-14).
    from utils.sembunyi_harga import pasang as pasang_penyaring_harga
    pasang_penyaring_harga(app)

    

    # Disable automatic trailing slash redirects to prevent CORS preflight issues

    app.url_map.strict_slashes = False

    

    # Initialize extensions

    db.init_app(app)

    migrate = Migrate(app, db)

    jwt = JWTManager(app)

    bcrypt = Bcrypt(app)
    
    # Initialize Redis caching
    cache = Cache()
    cache.init_app(app, config={
        'CACHE_TYPE': app.config['CACHE_TYPE'],
        'CACHE_REDIS_URL': app.config['CACHE_REDIS_URL'],
        'CACHE_DEFAULT_TIMEOUT': app.config['CACHE_DEFAULT_TIMEOUT'],
        'CACHE_KEY_PREFIX': app.config['CACHE_KEY_PREFIX']
    })
    
    # NOTE: don't overwrite app.extensions['cache'] here - Flask-Caching's own
    # cache.init_app() already stores its internal {cache: config} dict there,
    # and overwriting it with the raw Cache object breaks cache.set()/get()
    # everywhere (self.cache property does app.extensions["cache"][self]).
    # The Cache instance itself is kept under its own key for routes that
    # need direct access (e.g. reaching the underlying Redis client).
    app.extensions['cache_instance'] = cache

    app.bcrypt = bcrypt  # Make bcrypt accessible from app instance

    

    # Initialize rate limiting

    limiter = Limiter(

        key_func=get_client_ip,
        default_limits=["20000 per hour"],
        storage_uri="memory://"  # In-memory storage (no Redis needed)

    )
    # Exempt notifications from rate limiting to allow legitimate polling

    @limiter.request_filter

    def exempt_notifications():

        from flask import request

        return request.path.startswith('/api/notifications')

    

    limiter.init_app(app)

    app.limiter = limiter  # Make limiter accessible from app instance

    

    # Initialize security headers with Talisman (only in production)

    

    
    # Initialize security headers with Talisman (only in production)
    if os.getenv('FLASK_ENV', 'development') != 'development':
        talisman = Talisman(
            app,
            force_https=False,  # Cloudflared handles HTTPS
            strict_transport_security=False,  # Cloudflared handles HSTS
            session_cookie_http_only=True,
            session_cookie_secure=True,
            session_cookie_samesite='Lax',
            content_security_policy={
                'default-src': "'self'",
                'script-src': "'self' 'unsafe-inline' 'unsafe-eval'",
                'style-src': "'self' 'unsafe-inline'",
                'img-src': "'self' data: https:",
                'font-src': "'self' data:",
                'connect-src': "'self' https://erp.graterp.my.id https://api.graterp.my.id wss://erp.graterp.my.id",
                'frame-ancestors': "'none'",
            },
            feature_policy={
                'geolocation': "'none'",
                'microphone': "'none'",
                'camera': "'none'",
            }
        )
    
    # More permissive CORS for LAN access

    setup_i18n_middleware(app)

    

    # Initialize audit middleware (tracks all user activities except admin)

    from utils.audit_middleware import init_audit_middleware

    init_audit_middleware(app)

    

    # CORS configuration - allow production domain, local development, and LAN
    import socket
    
    allowed_origins = [
        'https://erp.graterp.my.id',
        'https://api.graterp.my.id',
        'http://erp.graterp.my.id',   # HTTP fallback for production
        'http://api.graterp.my.id',   # HTTP fallback for production
        'https://stag.graterp.my.id',      # Staging frontend
        'https://stag-api.graterp.my.id',  # Staging backend
        'https://erp.fsnindonesia.com',    # VPS frontend (fsnindonesia.com domain)
        'https://api.fsnindonesia.com',    # VPS backend
        'http://localhost:3000',
        'http://127.0.0.1:3000',
    ]
    
    # Auto-detect LAN IP addresses for development
    try:
        hostname = socket.gethostname()
        local_ips = socket.gethostbyname_ex(hostname)[2]
        for ip in local_ips:
            if ip.startswith('192.168.') or ip.startswith('10.') or ip.startswith('172.'):
                allowed_origins.append(f'http://{ip}:3000')
                print(f"✓ Added LAN origin: http://{ip}:3000")
    except Exception as e:
        print(f"Warning: Could not auto-detect LAN IP: {e}")

    

    CORS(app, 

         origins=allowed_origins,

         allow_headers=['Content-Type', 'Authorization', 'X-Requested-With'],

         methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS', 'PATCH'],

         expose_headers=['X-Npwp-Warnings', 'X-Npwp-Warning-Count', 'Content-Disposition'],

         supports_credentials=True)

    

    # Configure Swagger/OpenAPI documentation with Flasgger

    swagger_config = {

        "headers": [],

        "specs": [

            {

                "endpoint": 'apispec',

                "route": '/apispec.json',

                "rule_filter": lambda rule: True,

                "model_filter": lambda tag: True,

            }

        ],

        "static_url_path": "/flasgger_static",

        "swagger_ui": True,

        "specs_route": "/api/docs"

    }

    

    swagger_template = {

        "info": {

            "title": "ERP System API",

            "description": "Enterprise Resource Planning System API Documentation",

            "contact": {

                "name": "ERP System Support",

                "email": "servergms4@gmail.com"

            },

            "version": "1.0.0"

        },

        "security": [

            {

                "BearerAuth": []

            }

        ],

        "securityDefinitions": {

            "BearerAuth": {

                "type": "apiKey",

                "name": "Authorization",

                "in": "header",

                "description": "JWT Authorization header using the Bearer scheme. Example: 'Bearer {token}'"

            }

        }

    }

    

    Swagger(app, config=swagger_config, template=swagger_template)

    

    # Global handler for OPTIONS preflight requests

    @app.before_request

    def handle_preflight():

        from flask import request as req, make_response

        if req.method == 'OPTIONS':

            response = make_response()

            origin = req.headers.get('Origin', '*')

            # Allow specific origins or fallback

            if origin in allowed_origins or origin.endswith('.graterp.my.id'):

                response.headers.add('Access-Control-Allow-Origin', origin)

            else:

                response.headers.add('Access-Control-Allow-Origin', '*')

            response.headers.add('Access-Control-Allow-Headers', 'Content-Type,Authorization,X-Requested-With')

            response.headers.add('Access-Control-Allow-Methods', 'GET,POST,PUT,DELETE,OPTIONS,PATCH')

            response.headers.add('Access-Control-Allow-Credentials', 'true')

            return response

    

    # Import all blueprints

    from routes.health import health_bp

    from routes.auth import auth_bp

    from routes.products import products_bp

    from routes.warehouse import warehouse_bp

    from routes.sales import sales_bp

    from routes.purchasing import purchasing_bp

    from routes.production import production_bp

    from routes.finance_reports import finance_reports_bp
    from routes.finance_search import finance_search_bp
    from routes.finance_payment_import import finance_payment_import_bp
    from routes.finance import finance_bp

    from routes.bank_reconciliation import bank_reconciliation_bp

    from routes.hr import hr_bp

    from routes.hr_payroll import hr_payroll_bp

    from routes.hr_appraisal import hr_appraisal_bp

    from routes.hr_training import hr_training_bp

    from routes.hr_extended import hr_extended_bp

    from routes.hr_reports import hr_reports_bp

    from routes.work_roster import work_roster_bp

    from routes.settings import settings_bp

    from routes.mrp import mrp_bp

    from routes.quality import quality_bp
    from routes.keyword_manager import keyword_manager_bp
    from routes.config_manager import config_manager_bp

    from routes.quality_enhanced import quality_enhanced_bp
    from routes.spc import spc_bp

    from routes.reports import reports_bp
    from routes.report_scheduler import report_scheduler_bp
    from routes.custom_report import custom_report_bp

    from routes.dashboard import dashboard_bp

    from routes.shipping import shipping_bp
    from routes.handling_unit import handling_unit_bp

    from routes.maintenance import maintenance_bp
    
    from routes.asset_management import asset_bp

    from routes.wms_advanced import wms_advanced_bp

    from routes.maintenance_extended import maintenance_extended_bp
    from routes.spare_parts import spare_parts_bp
    from routes.fingerprint import fingerprint_bp

    from routes.rnd import rnd_bp

    from routes.waste import waste_bp

    from routes.oee import oee_bp
    from routes.ews import ews_bp
    from routes.machine_health import machine_health_bp
    from routes.import_data import import_bp

    from routes.returns import returns_bp

    from routes.purchase_invoice import purchase_invoice_bp
    from routes.purchase_down_payments import purchase_down_payments_bp
    from routes.record_attachments import record_attachments_bp
    from routes.pengawasan_ethanol import pengawasan_bp
    from routes.record_history import record_history_bp
    from routes.approval_email import approval_email_bp
    from routes.doc_actions import doc_actions_bp
    from routes.purchase_return import purchase_return_bp
    from routes.warehouse_enhanced import warehouse_enhanced_bp

    from routes.stock_opname import stock_opname_bp
    from routes.stock_transfer import stock_transfer_bp

    from routes.settings_extended import settings_extended_bp


    from routes.tv_display import tv_display_bp

    from routes.workflow_complete import workflow_complete_bp

    from routes.bom import bom_bp

    from routes.stock_input import stock_input_bp

    from routes.materials import materials_bp

    from routes.materials_crud import materials_crud_bp

    from routes.master_data_import import master_data_import_bp
    from routes.master_export import master_export_bp
    from routes.purchasing_export import purchasing_export_bp
    from routes.beranda_pemilik import beranda_pemilik_bp

    from routes.spk import spk_bp

    from routes.qc_batch_status import qc_batch_status_bp

    from routes.products_new import products_new_bp

    from routes.products_new_extended import products_new_extended_bp

    from routes.products_new_excel import products_new_excel_bp

    from routes.product_calculations import product_calc_bp

    from routes.workflow_integration import workflow_bp

    from routes.production_planning import planning_bp

    from routes.batch_scheduling import batch_scheduling_bp

    from routes.executive_dashboard import executive_dashboard_bp

    from routes.attendance import attendance_bp

    from routes.logs import logs_bp

    from routes.converting import converting_bp

    from routes.staff_leave import staff_leave_bp

    from routes.face_recognition import face_bp

    from routes.workspace import workspace_bp
    from routes.search import search_bp
    from routes.accurate_integration import accurate_bp
    

    app.register_blueprint(health_bp, url_prefix='/api')
    app.register_blueprint(accurate_bp, url_prefix='/api/integrations/accurate')

    app.register_blueprint(face_bp)  # Face Recognition - /api/face

    app.register_blueprint(auth_bp, url_prefix='/api/auth')

    

    # Import and register OAuth blueprint

    from routes.oauth import oauth_bp, init_oauth

    init_oauth(app)

    app.register_blueprint(oauth_bp, url_prefix='/api/oauth')

    app.register_blueprint(products_bp, url_prefix='/api/products')

    app.register_blueprint(bom_bp, url_prefix='/api/production')

    app.register_blueprint(warehouse_bp, url_prefix='/api/warehouse')

    app.register_blueprint(stock_input_bp, url_prefix='/api/warehouse')

    app.register_blueprint(materials_bp, url_prefix='/api/materials')

    app.register_blueprint(materials_crud_bp, url_prefix='/api/materials')
    app.register_blueprint(master_data_import_bp, url_prefix='/api/master-data')
    app.register_blueprint(master_export_bp, url_prefix='/api/master-data')
    app.register_blueprint(purchasing_export_bp, url_prefix='/api/purchasing/export')
    app.register_blueprint(beranda_pemilik_bp, url_prefix='/api/beranda-pemilik')
    app.register_blueprint(spk_bp, url_prefix='/api/spk')
    app.register_blueprint(qc_batch_status_bp, url_prefix='/api/qc-batch-status')

    app.register_blueprint(products_new_bp)

    app.register_blueprint(products_new_extended_bp)

    app.register_blueprint(products_new_excel_bp, url_prefix='/api/products-excel')

    app.register_blueprint(product_calc_bp)

    app.register_blueprint(sales_bp, url_prefix='/api/sales')

    app.register_blueprint(purchasing_bp, url_prefix='/api/purchasing')

    from routes.purchase_requisition import pr_bp
    app.register_blueprint(pr_bp, url_prefix='/api/purchasing')

    app.register_blueprint(purchase_invoice_bp, url_prefix='/api/purchasing')
    app.register_blueprint(doc_actions_bp, url_prefix='/api/doc-actions')
    app.register_blueprint(approval_email_bp, url_prefix='/api/approval-email')
    app.register_blueprint(record_history_bp, url_prefix='/api/history')
    app.register_blueprint(record_attachments_bp, url_prefix='/api/attachments')
    app.register_blueprint(pengawasan_bp, url_prefix='/api/pengawasan')
    app.register_blueprint(purchase_down_payments_bp, url_prefix='/api/purchasing/down-payments')
    # Imported since at least 2026-08 but never registered - the entire
    # Purchase Return feature was completely unreachable via API (and has no
    # frontend page yet either). Found+fixed 2026-09-11 while wiring its
    # Inventory/Invoice/GL effects on approval.
    app.register_blueprint(purchase_return_bp, url_prefix='/api/purchasing')

    app.register_blueprint(production_bp, url_prefix='/api/production')
    app.register_blueprint(ews_bp, url_prefix='/api/ews')

    

    # Import and register production input blueprint

    from routes.production_input import production_input_bp

    app.register_blueprint(production_input_bp, url_prefix='/api/production-input')

    # Downtime Action Items
    from routes.downtime_actions import downtime_actions_bp
    app.register_blueprint(downtime_actions_bp, url_prefix='/api/downtime-actions')

    app.register_blueprint(finance_bp, url_prefix='/api/finance')
    app.register_blueprint(finance_reports_bp, url_prefix='/api/finance/reports')
    app.register_blueprint(finance_search_bp, url_prefix='/api/finance/search')
    from utils.import_center import import_center_bp
    import imports  # noqa: F401  (mendaftarkan semua jenis impor)
    app.register_blueprint(import_center_bp, url_prefix='/api/imports')
    app.register_blueprint(finance_payment_import_bp, url_prefix='/api/finance/payment-import')

    app.register_blueprint(bank_reconciliation_bp, url_prefix='/api/finance/bank-reconciliation')

    app.register_blueprint(hr_bp, url_prefix='/api/hr')

    app.register_blueprint(hr_payroll_bp, url_prefix='/api/hr/payroll')

    app.register_blueprint(hr_appraisal_bp, url_prefix='/api/hr/appraisal')

    app.register_blueprint(hr_training_bp, url_prefix='/api/hr/training')

    app.register_blueprint(hr_extended_bp, url_prefix='/api/hr')
    app.register_blueprint(hr_reports_bp, url_prefix='/api/hr/reports')

    app.register_blueprint(attendance_bp, url_prefix='/api/attendance')

    app.register_blueprint(logs_bp, url_prefix='/api/logs')

    app.register_blueprint(workspace_bp, url_prefix='/api/workspace')  # Workspace API
    app.register_blueprint(search_bp, url_prefix='/api/search')  # Global Search API
    app.register_blueprint(converting_bp)  # Converting module - routes have /api/converting prefix

    app.register_blueprint(staff_leave_bp, url_prefix='/api/staff-leave')  # Staff Leave Request

    app.register_blueprint(work_roster_bp, url_prefix='/api/hr/work-roster')

    app.register_blueprint(settings_bp, url_prefix='/api/settings')

    app.register_blueprint(mrp_bp, url_prefix='/api/mrp')

    app.register_blueprint(keyword_manager_bp, url_prefix="/keywordedit")
    app.register_blueprint(config_manager_bp, url_prefix="/api/config")
    app.register_blueprint(quality_bp, url_prefix='/api/quality')

    app.register_blueprint(quality_enhanced_bp, url_prefix='/api/quality-enhanced')
    app.register_blueprint(spc_bp, url_prefix='/api/spc')

    app.register_blueprint(reports_bp, url_prefix='/api/reports')
    app.register_blueprint(report_scheduler_bp)
    app.register_blueprint(custom_report_bp)

    app.register_blueprint(dashboard_bp, url_prefix='/api/dashboard')

    app.register_blueprint(shipping_bp, url_prefix='/api/shipping')
    from routes.surat_jalan import surat_jalan_bp
    app.register_blueprint(surat_jalan_bp, url_prefix='/api/surat-jalan')
    app.register_blueprint(handling_unit_bp, url_prefix='/api/shipping')

    app.register_blueprint(maintenance_bp, url_prefix='/api/maintenance')
    
    app.register_blueprint(asset_bp, url_prefix='/api/assets')

    app.register_blueprint(maintenance_extended_bp, url_prefix='/api/maintenance')
    app.register_blueprint(spare_parts_bp, url_prefix='/api/spare-parts')
    app.register_blueprint(fingerprint_bp, url_prefix='/api/hr/fingerprint')

    app.register_blueprint(rnd_bp)  # New RND module with /api/rnd prefix

    app.register_blueprint(waste_bp, url_prefix='/api/waste')

    app.register_blueprint(oee_bp, url_prefix='/api/oee')
    app.register_blueprint(machine_health_bp)
    app.register_blueprint(returns_bp, url_prefix='/api/returns')

    app.register_blueprint(warehouse_enhanced_bp, url_prefix='/api/warehouse-enhanced')

    app.register_blueprint(wms_advanced_bp)  # WMS Advanced with /api/wms prefix

    app.register_blueprint(stock_opname_bp, url_prefix='/api/stock-opname')
    app.register_blueprint(stock_transfer_bp, url_prefix='/api/stock-transfers')

    

    # UoM (Unit of Measure) module

    from routes.uom import uom_bp

    app.register_blueprint(uom_bp, url_prefix='/api/uom')

    app.register_blueprint(settings_extended_bp, url_prefix='/api/settings')


    app.register_blueprint(tv_display_bp, url_prefix='/api/tv-display')

    app.register_blueprint(import_bp)

    

    # Import and register workflow blueprints

    from routes.workflow import workflow_bp as workflow_old_bp

    app.register_blueprint(workflow_old_bp, url_prefix='/api/workflow')

    app.register_blueprint(workflow_complete_bp, url_prefix='/api/workflow-complete')

    app.register_blueprint(workflow_bp, url_prefix='/api/workflow-integration')  # New integration workflow

    app.register_blueprint(planning_bp, url_prefix='/api/production-planning')  # Production Planning (MPS)
    app.register_blueprint(batch_scheduling_bp, url_prefix='/api/batch-scheduling')  # Batch Scheduling master data (Fase 2)

    

    # Import and register WIP Job Costing blueprint

    from routes.wip_job_costing import wip_job_costing_bp

    app.register_blueprint(wip_job_costing_bp, url_prefix='/api/wip')

    

    # Import and register Approval Workflow blueprint

    from routes.approval_workflow import approval_bp

    app.register_blueprint(approval_bp)

    

    # Import and register WIP Accounting blueprint

    from routes.wip_accounting import wip_accounting_bp

    app.register_blueprint(wip_accounting_bp)

    

    # Import and register Executive Dashboard blueprint

    app.register_blueprint(executive_dashboard_bp, url_prefix='/api/executive')

    

    # Import and register Product Changeover blueprint

    from routes.product_changeover import product_changeover_bp

    app.register_blueprint(product_changeover_bp, url_prefix='/api/production')

    

    # Import and register Weekly Production Plan blueprint

    from routes.weekly_production_plan import weekly_plan_bp

    app.register_blueprint(weekly_plan_bp, url_prefix='/api/production')

    

    # Import and register Work Order Monitoring blueprint

    from routes.work_order_monitoring import wo_monitoring_bp

    app.register_blueprint(wo_monitoring_bp)

    

    # Import and register Production Integration blueprint

    from routes.production_integration import production_integration_bp

    app.register_blueprint(production_integration_bp)

    

    # Import and register Schedule Grid blueprint

    from routes.schedule_grid import schedule_grid_bp

    app.register_blueprint(schedule_grid_bp, url_prefix='/api/production')

    

    # Import and register KPI Targets blueprint

    from routes.kpi_targets import kpi_targets_bp

    app.register_blueprint(kpi_targets_bp, url_prefix='/api/kpi-targets')

    

    # Import and register Document Management blueprint

    from routes.document_management import document_bp

    app.register_blueprint(document_bp)

    

    # Import and register System Monitor blueprint

    from routes.system_monitor import system_monitor_bp

    app.register_blueprint(system_monitor_bp, url_prefix='/api')

    

    # Import and register Notifications blueprint

    from routes.notifications import notifications_bp

    app.register_blueprint(notifications_bp, url_prefix='/api/notifications')

    

    # Import and register Email Notifications blueprint

    from routes.notifications_email import notifications_email_bp

    app.register_blueprint(notifications_email_bp, url_prefix='/api/email')

    

    # Import and register Backup blueprint

    from routes.backup import backup_bp

    app.register_blueprint(backup_bp, url_prefix='/api/settings')

    

    # Import and register Material Stock blueprint

    from routes.material_stock import material_stock_bp

    app.register_blueprint(material_stock_bp, url_prefix='/api')

    

    # Import and register BOM Management blueprint

    from routes.bom_management import bom_management_bp

    app.register_blueprint(bom_management_bp, url_prefix='/api')

    

    

    # Import and register User Manual blueprint

    from routes.user_manual import manual_bp

    app.register_blueprint(manual_bp, url_prefix='/api/manual')

    


    

    # Import and register Material Issue blueprint

    from routes.material_issue import material_issue_bp

    app.register_blueprint(material_issue_bp, url_prefix='/api/production')

    

    # Import and register Production Approval blueprint

    from routes.production_approval import production_approval_bp

    app.register_blueprint(production_approval_bp, url_prefix='/api/production')

    

    # Import and register Custom BOM blueprint

    from routes.custom_bom import custom_bom_bp

    app.register_blueprint(custom_bom_bp, url_prefix='/api/production')

    


    # Import and register Live Monitoring blueprint

    from routes.live_monitoring import live_monitoring_bp

    app.register_blueprint(live_monitoring_bp, url_prefix='/api/live-monitoring')

    

    # Import and register Pre-Shift Checklist blueprint

    from routes.pre_shift_checklist import pre_shift_checklist_bp

    app.register_blueprint(pre_shift_checklist_bp, url_prefix='/api/pre-shift-checklist')

    

    # Import and register DCC (Document Control Center) blueprint

    from routes.dcc import dcc_bp

    app.register_blueprint(dcc_bp, url_prefix='/api/dcc')

    

    # Import and register MBF Report blueprint
    from routes.mbf_report import mbf_report_bp
    app.register_blueprint(mbf_report_bp, url_prefix='/api/mbf-report')
    
    # ========================================
    # FG Conversion - WIP to Finish Good
    # ========================================
    from routes.fg_conversion import fg_conversion_bp
    app.register_blueprint(fg_conversion_bp)

    # ========================================
    # Expense & Reimbursement
    # ========================================
    from routes.expense import expense_bp
    app.register_blueprint(expense_bp, url_prefix='/api/expenses')
    from routes.akses_grup import akses_grup_bp
    app.register_blueprint(akses_grup_bp, url_prefix='/api/akses-grup')
    from routes.petty_cash import petty_cash_bp
    app.register_blueprint(petty_cash_bp, url_prefix='/api/petty-cash')

    # Bon Pembelian Barang: belanja di luar jalur PO -> Penerimaan -> Faktur,
    # dirinci per barang, boleh ketik bebas atau pilih dari daftar (2026-12-08).
    from routes.material_usage import material_usage_bp
    from routes.purchase_voucher import purchase_voucher_bp
    app.register_blueprint(purchase_voucher_bp, url_prefix='/api/purchase-vouchers')

    # Pemakaian Barang: produksi mencatat bahan yang benar-benar dipakai dari
    # Area Produksi - di sinilah jurnal Dr BDP / Cr Persediaan (2026-12-10).
    app.register_blueprint(material_usage_bp, url_prefix='/api/material-usages')
    from routes.efisiensi_mesin import efisiensi_bp
    app.register_blueprint(efisiensi_bp, url_prefix='/api/efisiensi-mesin')
    from routes.spk_batch import spk_batch_bp
    app.register_blueprint(spk_batch_bp, url_prefix='/api/spk-batch')
    from routes.rencana_bulanan import rencana_bulanan_bp
    app.register_blueprint(rencana_bulanan_bp, url_prefix='/api/rencana-bulanan')
    from routes.laporan_harian import laporan_harian_bp
    app.register_blueprint(laporan_harian_bp, url_prefix='/api/laporan-harian-produksi')
    from routes.bank_transfer import bank_transfer_bp
    app.register_blueprint(bank_transfer_bp, url_prefix='/api/finance/bank-transfers')

    # Laporan pemisahan tugas: siapa bisa mengajukan sekaligus meloloskan, dan
    # dokumen mana yang pengaju dan penyetujunya ternyata orang yang sama.
    from routes.sod_report import sod_bp
    app.register_blueprint(sod_bp, url_prefix='/api/sod')
    from routes.production_roll import production_roll_bp
    app.register_blueprint(production_roll_bp, url_prefix='/api/production/rolls')
    

    # Serve uploaded files

    from flask import send_from_directory

    

    @app.route('/uploads/chat/<filename>')

    def serve_chat_upload(filename):

        upload_folder = os.path.join(os.path.dirname(__file__), 'uploads', 'chat')

        return send_from_directory(upload_folder, filename)



    @app.route('/uploads/company/<filename>')

    def serve_company_upload(filename):

        upload_folder = os.path.join(os.path.dirname(__file__), 'uploads', 'company')

        return send_from_directory(upload_folder, filename)

    

    # Public company info endpoint for showcase page (no auth required)

    @app.route('/api/company/public', methods=['GET'])

    def get_public_company_info():

        try:

            from models import CompanyProfile

            from company_config.company import COMPANY_NAME
            company_profile = CompanyProfile.query.first()

            

            if company_profile:

                return {

                    'name': company_profile.company_name,

                    'industry': company_profile.industry or 'Manufacturing',

                    'website': company_profile.website or '',

                    'city': company_profile.city or 'Jakarta'

                }, 200

            else:

                return {


                }, 200

        except Exception as e:

            from company_config.company import COMPANY_NAME
            return {

                
            }, 200



    # System status and statistics endpoint for showcase page

    @app.route('/api/status', methods=['GET'])
    def system_status():
        try:
            from models import User, Product, Customer, Supplier, WorkOrder, SalesOrder
            from models.production import ShiftProduction, PackingList, Machine, BillOfMaterials, WIPStock, WIPStockMovement
            from models.product import Material
            from models.purchasing import PurchaseOrder

            total_users = User.query.count()
            total_products = Product.query.count()
            total_materials = Material.query.count()
            total_customers = Customer.query.count()
            total_suppliers = Supplier.query.count()
            total_work_orders = WorkOrder.query.count()
            total_sales_orders = SalesOrder.query.count()
            total_purchase_orders = PurchaseOrder.query.count()
            total_shift_productions = ShiftProduction.query.count()
            total_packing_lists = PackingList.query.count()
            total_machines = Machine.query.count()
            total_boms = BillOfMaterials.query.count()
            total_wip_stocks = WIPStock.query.count()
            total_wip_movements = WIPStockMovement.query.count()

            total_records = (
                total_users + total_products + total_materials + total_customers +
                total_suppliers + total_work_orders + total_sales_orders +
                total_purchase_orders + total_shift_productions + total_packing_lists +
                total_machines + total_boms + total_wip_stocks + total_wip_movements
            )

            from models import CompanyProfile
            company_profile = CompanyProfile.query.first()
            company_name = company_profile.company_name if company_profile else 'PT. Gratia Makmur Sentosa'

            return {
                'status': 'online',
                'message': 'ERP System is running',
                'version': '1.0.0',
                'company': company_name,
                'statistics': {
                    'total_users': total_users,
                    'total_products': total_products,
                    'total_materials': total_materials,
                    'total_customers': total_customers,
                    'total_suppliers': total_suppliers,
                    'total_work_orders': total_work_orders,
                    'total_sales_orders': total_sales_orders,
                    'total_shift_productions': total_shift_productions,
                    'total_packing_lists': total_packing_lists,
                    'total_records': total_records,
                    'active_modules': 27,
                    'breakdown': {
                        'users': total_users,
                        'products': total_products,
                        'materials': total_materials,
                        'customers': total_customers,
                        'suppliers': total_suppliers,
                        'work_orders': total_work_orders,
                        'sales_orders': total_sales_orders,
                        'shift_productions': total_shift_productions,
                        'packing_lists': total_packing_lists,
                        'machines': total_machines,
                        'boms': total_boms,
                        'wip_movements': total_wip_movements
                    }
                }
            }, 200

        except Exception as e:

            # Fallback if database not ready

            from company_config.company import COMPANY_NAME
            return {

                'status': 'online',

                'message': 'ERP System is running (DB initializing)',

                'version': '1.0.0',

                'company': COMPANY_NAME,

                'statistics': {

                    'total_users': 0,

                    'total_products': 0,

                    'total_customers': 0,

                    'total_suppliers': 0,

                    'total_work_orders': 0,

                    'total_sales_orders': 0,

                    'total_records': 0,

                    'active_modules': 16

                }

            }, 200

    

    # Create required directories

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    os.makedirs(app.config['BACKUP_FOLDER'], exist_ok=True)

    # Register production event listeners
    try:
        from utils.production_events import register_production_events
        register_production_events(app)
    except Exception as e:
        print(f"Warning: Could not register production events: {str(e)}")

    # Register EWS event listeners
    try:
        from utils.ews_events import register_ews_events
        register_ews_events(app)
    except Exception as e:
        print(f"Warning: Could not register EWS events: {str(e)}")
    # Register quality event listeners

    try:

        from utils.quality_events import register_quality_events

        register_quality_events(app)

    except Exception as e:

        print(f"Warning: Could not register quality events: {str(e)}")



    # Initialize Flask-SocketIO

    try:

        socketio.init_app(

            app,

            cors_allowed_origins="*",

            async_mode='threading',

            logger=False,

            engineio_logger=False

        )

        print("\u2713 WebSocket (Flask-SocketIO) initialized")

    except Exception as e:

        print(f"Warning: Could not initialize SocketIO: {str(e)}")

    try:
        from utils.scheduled_jobs import register_scheduled_jobs
        register_scheduled_jobs(app)
    except Exception as e:
        print(f"Warning: Could not register scheduled jobs: {str(e)}")

    return app

def create_initial_data(app):

    """Create initial data for the system"""

    from models import (

        User, Role, Permission, CompanyProfile, SystemSetting,

        ProductCategory, WarehouseZone, Department, ShiftSchedule, WasteCategory

    )

    

    # Check if admin user exists

    admin_user = User.query.filter(

        (User.username == 'admin') | (User.email == 'admin@gratiams.com')

    ).first()

    

    if not admin_user:
        # Admin user doesn't exist - this should only happen on first setup
        # Password should be set manually by the system administrator
        print("⚠️  Admin user not found. Please create admin user manually or run setup script.")
        print("    For security reasons, default passwords are not created automatically.")
    else:
        print("✓ Admin user already exists")

    

    # Create default roles

    roles_data = [

        {'name': 'Administrator', 'description': 'Full system access'},

        {'name': 'Manager', 'description': 'Department manager access'},

        {'name': 'Supervisor', 'description': 'Supervisor access'},

        {'name': 'Operator', 'description': 'Production operator access'},

        {'name': 'Quality Control', 'description': 'Quality control access'},

        {'name': 'Warehouse Staff', 'description': 'Warehouse operations access'},

        {'name': 'Sales', 'description': 'Sales operations access'},

        {'name': 'Purchasing', 'description': 'Purchasing operations access'},

    ]

    

    for role_data in roles_data:

        if not Role.query.filter_by(name=role_data['name']).first():

            role = Role(**role_data)

            db.session.add(role)

    

    try:

        db.session.commit()

        print("✓ Default roles created")

    except Exception as e:

        db.session.rollback()

        print(f"Roles may already exist: {e}")

    

    # Create company profile

    from company_config.company import COMPANY_NAME
    if not CompanyProfile.query.first():

        company = CompanyProfile(

            company_name=COMPANY_NAME,

            legal_name=COMPANY_NAME,

            industry='',

            email='',

            country='Indonesia',

            currency='IDR',

            timezone='Asia/Jakarta',

            updated_by=admin_user.id if admin_user else 1

        )

        db.session.add(company)

        try:

            db.session.commit()

            print("✓ Company profile created")

        except Exception as e:

            db.session.rollback()

            print(f"Company profile error: {e}")

    

    # Create default system settings

    if not SystemSetting.query.first():

        system_settings_data = [

            # System preferences

            {'setting_key': 'language', 'setting_category': 'system', 'setting_name': 'Language', 'setting_value': 'id', 'data_type': 'string', 'is_editable': True},

            {'setting_key': 'dateFormat', 'setting_category': 'system', 'setting_name': 'Date Format', 'setting_value': 'DD/MM/YYYY', 'data_type': 'string', 'is_editable': True},

            {'setting_key': 'timeFormat', 'setting_category': 'system', 'setting_name': 'Time Format', 'setting_value': '24', 'data_type': 'string', 'is_editable': True},

            {'setting_key': 'weekStart', 'setting_category': 'system', 'setting_name': 'Week Start', 'setting_value': 'monday', 'data_type': 'string', 'is_editable': True},

            {'setting_key': 'fiscalYearStart', 'setting_category': 'system', 'setting_name': 'Fiscal Year Start', 'setting_value': 'january', 'data_type': 'string', 'is_editable': True},

            

            # UI preferences

            {'setting_key': 'theme', 'setting_category': 'ui', 'setting_name': 'Theme', 'setting_value': 'light', 'data_type': 'string', 'is_editable': True},

            

            # Backup settings

            {'setting_key': 'autoBackup', 'setting_category': 'backup', 'setting_name': 'Auto Backup', 'setting_value': 'true', 'data_type': 'boolean', 'is_editable': True},

            {'setting_key': 'backupFrequency', 'setting_category': 'backup', 'setting_name': 'Backup Frequency', 'setting_value': 'daily', 'data_type': 'string', 'is_editable': True},

            

            # Notification settings

            {'setting_key': 'emailNotifications', 'setting_category': 'notifications', 'setting_name': 'Email Notifications', 'setting_value': 'true', 'data_type': 'boolean', 'is_editable': True},

            {'setting_key': 'smsNotifications', 'setting_category': 'notifications', 'setting_name': 'SMS Notifications', 'setting_value': 'false', 'data_type': 'boolean', 'is_editable': True},

            

            # Security settings

            {'setting_key': 'session_timeout_minutes', 'setting_category': 'security', 'setting_name': 'Session Timeout (Minutes)', 'setting_value': '60', 'data_type': 'integer', 'is_editable': True},

        ]

        

        for setting_data in system_settings_data:

            setting = SystemSetting(

                updated_by=admin_user.id if admin_user else 1,

                **setting_data

            )

            db.session.add(setting)

        

        try:

            db.session.commit()

            print("✓ Default system settings created")

        except Exception as e:

            db.session.rollback()

            print(f"System settings error: {e}")

    

    # Create product categories

    categories_data = [

        {'code': 'WET', 'name': 'Wet Tissue'},

        {'code': 'DRY', 'name': 'Dry Tissue'},

        {'code': 'ANT', 'name': 'Antiseptic'},

        {'code': 'SAN', 'name': 'Sanitizer'},

        {'code': 'PTW', 'name': 'Paper Towel'},

        {'code': 'FAC', 'name': 'Facial Tissue'},

        {'code': 'BWI', 'name': 'Baby Wipes'},

        {'code': 'OTH', 'name': 'Other Nonwoven Products'},

    ]

    

    for cat_data in categories_data:

        if not ProductCategory.query.filter_by(code=cat_data['code']).first():

            category = ProductCategory(**cat_data)

            db.session.add(category)

    

    try:

        db.session.commit()

        print("✓ Product categories created")

    except Exception as e:

        db.session.rollback()

        print(f"Product categories error: {e}")

    

    # Create warehouse zones

    zones_data = [

        {'code': 'ZONE-A', 'name': 'Finished Goods', 'material_type': 'finished_goods'},

        {'code': 'ZONE-B', 'name': 'Raw Materials', 'material_type': 'raw_materials'},

        {'code': 'ZONE-C', 'name': 'Packaging Materials', 'material_type': 'packaging_materials'},

        {'code': 'ZONE-D', 'name': 'Chemical Materials', 'material_type': 'chemical_materials'},

    ]

    

    for zone_data in zones_data:

        if not WarehouseZone.query.filter_by(code=zone_data['code']).first():

            zone = WarehouseZone(**zone_data)

            db.session.add(zone)

    

    try:

        db.session.commit()

        print("✓ Warehouse zones created")

    except Exception as e:

        db.session.rollback()

        print(f"Warehouse zones error: {e}")

    

    # Create departments

    departments_data = [

        {'code': 'PROD', 'name': 'Production'},

        {'code': 'QC', 'name': 'Quality Control'},

        {'code': 'WH', 'name': 'Warehouse'},

        {'code': 'SALES', 'name': 'Sales & Marketing'},

        {'code': 'PURCH', 'name': 'Purchasing'},

        {'code': 'RD', 'name': 'Research & Development'},

        {'code': 'MAINT', 'name': 'Maintenance'},

        {'code': 'HR', 'name': 'Human Resources'},

        {'code': 'FIN', 'name': 'Finance & Accounting'},

    ]

    

    for dept_data in departments_data:

        if not Department.query.filter_by(code=dept_data['code']).first():

            dept = Department(**dept_data)

            db.session.add(dept)

    

    try:

        db.session.commit()

        print("✓ Departments created")

    except Exception as e:

        db.session.rollback()

        print(f"Departments error: {e}")

    

    # Create shift schedules

    from datetime import time

    shifts_data = [

        {'name': 'Shift 1 (Pagi)', 'shift_type': 'morning', 'start_time': time(7, 0), 'end_time': time(15, 0), 'color_code': '#3B82F6'},

        {'name': 'Shift 2 (Siang)', 'shift_type': 'afternoon', 'start_time': time(15, 0), 'end_time': time(23, 0), 'color_code': '#10B981'},

        {'name': 'Shift 3 (Malam)', 'shift_type': 'night', 'start_time': time(23, 0), 'end_time': time(7, 0), 'color_code': '#8B5CF6'},

    ]

    

    for shift_data in shifts_data:

        if not ShiftSchedule.query.filter_by(name=shift_data['name']).first():

            shift = ShiftSchedule(**shift_data)

            db.session.add(shift)

    

    try:

        db.session.commit()

        print("✓ Shift schedules created")

    except Exception as e:

        db.session.rollback()

        print(f"Shift schedules error: {e}")

    

    # Create waste categories

    waste_categories_data = [

        {'code': 'PROD-WASTE', 'name': 'Production Waste', 'waste_type': 'production_waste', 'hazard_level': 'low'},

        {'code': 'PACK-WASTE', 'name': 'Packaging Waste', 'waste_type': 'packaging_waste', 'hazard_level': 'none'},

        {'code': 'CHEM-WASTE', 'name': 'Chemical Waste', 'waste_type': 'chemical_waste', 'hazard_level': 'high'},

        {'code': 'GEN-WASTE', 'name': 'General Waste', 'waste_type': 'general_waste', 'hazard_level': 'none'},

    ]

    

    for waste_data in waste_categories_data:

        if not WasteCategory.query.filter_by(code=waste_data['code']).first():

            waste_cat = WasteCategory(**waste_data)

            db.session.add(waste_cat)

    

    try:

        db.session.commit()

        print("✓ Waste categories created")

    except Exception as e:

        db.session.rollback()

        print(f"Waste categories error: {e}")

    

    print("✓ Initial data setup completed")



if __name__ == '__main__':

    app = create_app()

    # Get company name from database or config
    try:
        with app.app_context():
            from models import CompanyProfile
            company_profile = CompanyProfile.query.first()
            if company_profile and company_profile.company_name:
                company_name = company_profile.company_name
            else:
                from company_config.company import COMPANY_NAME
                company_name = COMPANY_NAME
    except:
        from company_config.company import COMPANY_NAME
        company_name = COMPANY_NAME
    
    print("\n" + "="*60)

    print("  SMITH - ERP System")

    print("  Nonwoven Manufacturing ERP")

    print("="*60)

    _port = int(os.getenv('PORT', 5000))
    print(f"\n\u2713 Server starting on http://localhost:{_port}")
    print(f"\u2713 WebSocket: ws://localhost:{_port}")

    print("\n" + "="*60 + "\n")

    socketio.run(app, debug=True, host='0.0.0.0', port=_port, allow_unsafe_werkzeug=True, use_reloader=False)

