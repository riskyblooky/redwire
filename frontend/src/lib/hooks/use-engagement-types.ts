// Engagement types are the 'engagement' category of the configurable types.
import {
    useConfigurableTypes, useCreateConfigurableType, useUpdateConfigurableType, useDeleteConfigurableType,
    type ConfigurableType,
} from './use-configurable-types';

export type EngagementType = ConfigurableType;

export const useEngagementTypes = () => useConfigurableTypes('engagement');
export const useCreateEngagementType = () => useCreateConfigurableType('engagement');
export const useUpdateEngagementType = () => useUpdateConfigurableType('engagement');
export const useDeleteEngagementType = () => useDeleteConfigurableType('engagement');
