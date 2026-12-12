import {
    GeneralSchema,
    GeneralProfileFields,
    generalProfileDefaultValue,
} from "./general";
import { FC } from "react";

export type ProfileConfig = [typeof GeneralSchema, FC, object];

export const generalProfile: ProfileConfig = [
    GeneralSchema,
    GeneralProfileFields,
    generalProfileDefaultValue,
];
