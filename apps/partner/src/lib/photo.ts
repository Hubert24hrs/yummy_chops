import { smallerPhoto } from "@gudmeal/ui";

export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];

/**
 * A shop's photo before it is sent: at most 1200 px on its longer side (a menu shows it far smaller; a request to our team
 * keeps more). It is always drawn again, also when it is small: everybody can open a menu's photos, and a phone writes the
 * place where it was into them.
 */
export async function shrinkPhoto(file: File, longSide = 1200): Promise<string> {
  if (!PHOTO_TYPES.includes(file.type)) throw new Error("Choose a JPEG, PNG or WebP photo");
  return smallerPhoto(file, longSide);
}

/** The CSV template a shop fills in (the same as GET /v1/partner/menu-template.csv). */
export const MENU_TEMPLATE =
  "category,name,price,size,brand,description,available,tags,type,serves,allergens,suitable for,number left\n" +
  "Drinks,Table water,2300,75 cl x 12,Eva,A pack of 12 bottles,yes,water,drink,,,,40\n" +
  "Rice and pasta,Long grain rice,18500,5 kg,Mama Gold,,yes,rice,,,,,\n" +
  'Rice dishes,Party jollof tray,18000,,,Smoky jollof with fried fish,yes,jollof,main,4,fish,"halal, gluten free",\n';
