import { createContext, useContext } from 'react'
export type ManagementTool='room'|'chat'|'schedules'
export const ManagementToolsContext=createContext<((tool:ManagementTool)=>void)|null>(null)
export function useManagementTools(){const value=useContext(ManagementToolsContext);if(!value)throw new Error('Management tools require the room provider');return value}
