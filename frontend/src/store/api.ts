import { getBaseURL } from '../utils/apiConfig'
import { announceItemChange } from '../utils/itemsChanged'
import { createApi, fetchBaseQuery, BaseQueryFn, FetchArgs, FetchBaseQueryError } from '@reduxjs/toolkit/query/react'
import type { RootState } from './index'

// Auto-detect the correct API base URL with better network handling
const getApiBaseUrl = () => `${getBaseURL()}/api`;

const rawBaseQuery = fetchBaseQuery({
  baseUrl: getApiBaseUrl(),
  prepareHeaders: (headers, { getState }) => {
    // localStorage first: a token renewed in the background is written there (and mirrored into Redux).
    const token = localStorage.getItem('token') || (getState() as RootState).auth.token
    if (token) {
      headers.set('Authorization', `Bearer ${token}`)
    }
    return headers
  },
})

// Custom event for session expiry
export const SESSION_EXPIRED_EVENT = 'session-expired';

// Wrapper to handle 401 errors and dispatch session expired event
const baseQuery: BaseQueryFn<string | FetchArgs, unknown, FetchBaseQueryError> = async (args, api, extraOptions) => {
  const result = await rawBaseQuery(args, api, extraOptions);
  
  if (result.error && result.error.status === 401) {
    // Dispatch custom event for session expiry
    window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT));
  }
  if (!result.error && typeof args !== 'string') announceItemChange(args.method, args.url);
  
  return result;
};

export const api = createApi({
  reducerPath: 'api',
  baseQuery,
  tagTypes: [
    'Products',
    'Material',
    'Accurate',
    'Materials',
    'Suppliers',
    'ApprovedVendors',
    'PricingConditions',
    'CustomerMaterialInfo',
    'JobPositions',
    'FunctionalLocations',
    'Customers',
    'SalesOrders',
    'PurchaseOrders',
    'WorkOrders',
    'Machines',
    'Employees',
    'Departments', 
    'Shifts',
    'UsersIcon',
    'Roles',
    'Permissions',
    'Settings',
    'Warehouse',
    'Inventory',
    'QualityTests',
    'Quality',
    'Maintenance',
    'Projects',
    'MRP',
    'OEE',
    'EWS',
    'Waste',
    'Notifications',
    'Dashboard',
    'Shipping',
    'Finance',
    'HR',
    'Reports',
    'Approvals',
    'RFQs',
    'Quotes',
    'Contracts',
    'Sales',
    'Roster',
    // HR Extended tags
    'Attendance',
    'Leaves',
    'Payroll',
    'Appraisal',
    'Training',
    // R&D tags
    'RD',
    'Experiments',
    'ProductDevelopments',
    // Pre-Shift Checklist
    'PreShiftChecklist',
    // Warehouse Enhanced
    'WarehouseEnhanced',
    'WarehouseAlerts',
    'Production',
    'Positions',
    'OEEAlert',
    'QualityEnhanced',
    'QualityAlerts',
    'QualityAnalytics',
    'QualityTargets',
    'QualityAudits',
    'QualityTraining',
    'ChartOfAccounts',
    'UomConversions',
    'ProductionRecipes',
  ],
  endpoints: () => ({}),
})
