import React, { useState } from 'react';
import { 
  ShieldCheckIcon, 
  CurrencyDollarIcon, 
  ServerStackIcon, 
  DocumentChartBarIcon,
  ExclamationTriangleIcon
} from '@heroicons/react/24/outline';

interface SystemMetrics {
  totalQueries: number;
  totalCostUSD: number;
  avgLatencyMs: number;
  hallucinationRate: number;
  activeUsers: number;
}

interface Incident {
  id: string;
  type: string;
  user: string;
  timestamp: string;
  status: 'Resolved' | 'Investigating' | 'Open';
}

export const AdminDashboard: React.FC = () => {
  // In a real app, these would be fetched from /api/v1/admin/metrics
  const [metrics] = useState<SystemMetrics>({
    totalQueries: 14203,
    totalCostUSD: 14.23,
    avgLatencyMs: 1205,
    hallucinationRate: 0.012, // 1.2%
    activeUsers: 45
  });

  const [incidents] = useState<Incident[]>([
    { id: 'INC-101', type: 'Prompt Injection Attempt', user: 'dev_user_4', timestamp: '2026-06-07T10:15:00Z', status: 'Resolved' },
    { id: 'INC-102', type: 'High Latency (> 5s)', user: 'system', timestamp: '2026-06-07T09:45:00Z', status: 'Investigating' },
    { id: 'INC-103', type: 'Hallucination Feedback', user: 'ops_lead', timestamp: '2026-06-06T18:20:00Z', status: 'Open' }
  ]);

  return (
    <div className="min-h-screen bg-slate-900 text-slate-200 p-8">
      <div className="max-w-7xl mx-auto">
        <header className="mb-8 flex justify-between items-center">
          <div>
            <h1 className="text-3xl font-bold text-white flex items-center gap-3">
              <ShieldCheckIcon className="w-8 h-8 text-indigo-400" />
              Enterprise Platform Governance
            </h1>
            <p className="text-slate-400 mt-2">NIST AI RMF Compliant Operations Dashboard</p>
          </div>
          <button className="bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-2 rounded-md font-medium transition-colors">
            Export Audit Logs (CSV)
          </button>
        </header>

        {/* Top-level SLO Metrics */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
          <div className="bg-slate-800 border border-slate-700 p-6 rounded-xl shadow-lg">
            <div className="flex items-center gap-3 text-emerald-400 mb-2">
              <ServerStackIcon className="w-5 h-5" />
              <h3 className="font-semibold text-sm tracking-wide uppercase">P95 Latency</h3>
            </div>
            <p className="text-3xl font-bold text-white">{metrics.avgLatencyMs} ms</p>
            <p className="text-xs text-slate-500 mt-2">SLO: &lt; 4000ms</p>
          </div>

          <div className="bg-slate-800 border border-slate-700 p-6 rounded-xl shadow-lg">
            <div className="flex items-center gap-3 text-rose-400 mb-2">
              <ExclamationTriangleIcon className="w-5 h-5" />
              <h3 className="font-semibold text-sm tracking-wide uppercase">Hallucination Rate</h3>
            </div>
            <p className="text-3xl font-bold text-white">{(metrics.hallucinationRate * 100).toFixed(1)}%</p>
            <p className="text-xs text-slate-500 mt-2">SLO: &lt; 3.0% (Action Required if breached)</p>
          </div>

          <div className="bg-slate-800 border border-slate-700 p-6 rounded-xl shadow-lg">
            <div className="flex items-center gap-3 text-sky-400 mb-2">
              <DocumentChartBarIcon className="w-5 h-5" />
              <h3 className="font-semibold text-sm tracking-wide uppercase">Total Queries</h3>
            </div>
            <p className="text-3xl font-bold text-white">{metrics.totalQueries.toLocaleString()}</p>
            <p className="text-xs text-slate-500 mt-2">{metrics.activeUsers} Active Users</p>
          </div>

          <div className="bg-slate-800 border border-slate-700 p-6 rounded-xl shadow-lg">
            <div className="flex items-center gap-3 text-amber-400 mb-2">
              <CurrencyDollarIcon className="w-5 h-5" />
              <h3 className="font-semibold text-sm tracking-wide uppercase">LLM Cost</h3>
            </div>
            <p className="text-3xl font-bold text-white">${metrics.totalCostUSD.toFixed(2)}</p>
            <p className="text-xs text-slate-500 mt-2">Across all models (Gemini + Fallbacks)</p>
          </div>
        </div>

        {/* Security and Incident Tracking */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
          <div className="lg:col-span-2 bg-slate-800 border border-slate-700 rounded-xl shadow-lg overflow-hidden">
            <div className="p-6 border-b border-slate-700">
              <h2 className="text-xl font-bold text-white">Active Security Incidents & Investigations</h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead className="bg-slate-900 text-slate-400 text-xs uppercase tracking-wider">
                  <tr>
                    <th className="px-6 py-4 font-medium">Incident ID</th>
                    <th className="px-6 py-4 font-medium">Type</th>
                    <th className="px-6 py-4 font-medium">User / Source</th>
                    <th className="px-6 py-4 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-700">
                  {incidents.map(inc => (
                    <tr key={inc.id} className="hover:bg-slate-750 transition-colors">
                      <td className="px-6 py-4 whitespace-nowrap text-indigo-400 font-medium">{inc.id}</td>
                      <td className="px-6 py-4">{inc.type}</td>
                      <td className="px-6 py-4 text-slate-400">{inc.user}</td>
                      <td className="px-6 py-4">
                        <span className={`px-3 py-1 rounded-full text-xs font-medium border ${
                          inc.status === 'Resolved' ? 'bg-emerald-900/30 border-emerald-500/50 text-emerald-400' :
                          inc.status === 'Investigating' ? 'bg-amber-900/30 border-amber-500/50 text-amber-400' :
                          'bg-rose-900/30 border-rose-500/50 text-rose-400'
                        }`}>
                          {inc.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="bg-slate-800 border border-slate-700 p-6 rounded-xl shadow-lg">
            <h2 className="text-xl font-bold text-white mb-6">Quick Actions</h2>
            <div className="space-y-4">
              <button className="w-full text-left bg-slate-700 hover:bg-slate-600 p-4 rounded-lg transition-colors group">
                <h4 className="font-semibold text-white group-hover:text-indigo-400">Trigger Feedback Flywheel</h4>
                <p className="text-xs text-slate-400 mt-1">Extract negative feedback into Eval cases</p>
              </button>
              <button className="w-full text-left bg-slate-700 hover:bg-slate-600 p-4 rounded-lg transition-colors group">
                <h4 className="font-semibold text-white group-hover:text-indigo-400">Run Offline Evals</h4>
                <p className="text-xs text-slate-400 mt-1">Execute baseline and adversarial test suites</p>
              </button>
              <button className="w-full text-left bg-slate-700 hover:bg-slate-600 p-4 rounded-lg transition-colors group">
                <h4 className="font-semibold text-white group-hover:text-indigo-400">Manage ACLs</h4>
                <p className="text-xs text-slate-400 mt-1">Update Document-level Role Mappings</p>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
