import { createContext, useContext } from 'react'

export const RequestReviewContext=createContext<(id:string)=>void>(()=>{})
export const useRequestReview=()=>useContext(RequestReviewContext)
